import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { PrintSetup } from "./PrintSetup";
import { IDLE } from "../fixtures";
import { mockApi } from "../testing";
import type { Model } from "../library";

const MID = "aaaaaaaaaaaa";
const h = vi.hoisted(() => {
  const at = (x: number) => [1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, x, 50, 0, 1];
  const part = (id: string, name: string, x: number) => ({ id, object_id: id.split("#")[0], name, colours: [1], transform: at(x), bbox: [x, 50, 0, x + 20, 70, 10], tris: 1, offset: 0, count: 0 });
  const mesh = { positions: new Float32Array(0), colours: new Uint8Array(0) };
  return { file: { origin: [0, 0], parts: [part("1#0", "Lid", 10), part("2#0", "Base", 100), part("3#0", "Clip", 160)], ...mesh },
    flat: { origin: [0, 0], parts: [part("+", "Bar", 60)], ...mesh, part_settings: { values: { wall_loops: 6 }, areas: [] }, settings_lost: ["Layer height"] } };
});
vi.mock("../editor/parts", async (orig) => ({ ...(await orig<object>()), loadParts: vi.fn(async () => h.file), loadFlat: vi.fn(async () => h.flat) }));
vi.mock("../editor/PlateView", () => ({ PlateView: (p: { tinted?: string[]; onPick?: (id: string) => void }) => (
  <div data-testid="plate-view" data-tinted={(p.tinted ?? []).join(",")}>{p.onPick && <button onClick={() => p.onPick!("1#0")}>tap Lid</button>}</div>) }));

const MODEL: Model = { id: "m1", name: "box", source: "phone", source_url: null, ext: "3mf", created: "2026-01-01", status: "ready", error: null,
  info: { kind: "bambu", app: "BambuStudio", colours_known: true, filaments: [{ index: 1, colour: "#ffffff", type: "PLA" }],
    plates: [{ index: 1, name: "P1", objects: [], colours: [1], missing_colours: [], thumbnail: null }] } };
const PROCESS = "0.20 Balanced – PrintEase";
const PRESET = { layer_height: 0.2, wall_loops: 2, sparse_infill_density: 15, supports: false, brim_type: "no_brim", brim_width: 5 };
const step = (id: string, group: string, label: string, unit: string, min: number, max: number, s: number) => ({ id, group, label, kind: "stepper", unit, min, max, step: s, choices: [] });
const SPEC = { groups: [["quality", "Quality"], ["strength", "Strength"]], settings: [
  step("layer_height", "quality", "Layer height", "mm", 0.08, 0.32, 0.04), step("wall_loops", "strength", "Walls", "", 1, 10, 1), step("sparse_infill_density", "strength", "Infill", "%", 0, 100, 5),
  { id: "supports", group: "support", label: "Supports", kind: "toggle", unit: "", min: null, max: null, step: null, choices: [] },
  { id: "brim_type", group: "adhesion", label: "Brim", kind: "choice", unit: "", min: null, max: null, step: null, choices: [["no_brim", "Off"], ["auto_brim", "Auto"], ["outer_only", "Outer only"]] },
  step("brim_width", "adhesion", "Brim width", "mm", 0, 20, 1)] };
const OWN = { parts_own: { "1": { values: { wall_loops: 4, supports: false }, areas: [{ name: "Rib", kind: "modifier", values: { wall_loops: 8 } }] } } };
const start = async (d: object = {}, model: Model = MODEL) => {
  const calls = mockApi({
    "GET /api/library/models/m1/defaults": { body: { process: PROCESS, designer: {}, overrides: PRESET, preset_values: PRESET, setup: null, suggested_newer: false, ...d } },
    "GET /api/settings/spec": { body: SPEC }, "GET /api/settings/presets": { body: [] },
    "GET /api/library/presets": { body: { process: [PROCESS], default: PROCESS } },
    "PUT /api/library/models/m1/plates/1/setup": { body: { setup: {}, updated: "x" } },
    "POST /api/library/models/m1/plates/1/arrange": { body: { parts: h.file.parts.map((p) => ({ id: p.id, include: true, transform: p.transform })) } },
    "POST /api/library/models/m1/slices": { status: 202, body: { id: "s1", model_id: "m1", plate: 1, status: "queued" } },
  });
  render(<PrintSetup model={model} plate={1} status={IDLE} onSliced={() => {}} />);
  await screen.findByRole("button", { name: "Manage" });
  return calls;
};
type Calls = ReturnType<typeof mockApi>;
const sent = async (calls: Calls) => {
  await userEvent.click(screen.getByRole("button", { name: "Slice" }));
  await waitFor(() => expect(calls.some((c) => c.method === "POST" && c.url.endsWith("/slices"))).toBe(true));
  return calls.find((c) => c.method === "POST" && c.url.endsWith("/slices"))!.body;
};
const saved = (calls: Calls) => waitFor(() => { const c = calls.filter((x) => x.method === "PUT").at(-1); expect(c).toBeTruthy(); return c!.body; }, { timeout: 2500 });
const theSwitch = () => screen.queryByRole("switch", { name: "Use per-part settings" });
const card = () => screen.getByRole("region", { name: "Per-part settings" });
const tapPart = async (name: string) => {
  if (!screen.queryByRole("dialog", { name: "Parts" })) await userEvent.click(screen.getByRole("button", { name: "Manage" }));
  await userEvent.click(screen.getByRole("button", { name: `${name} settings` }));
  return screen.getByRole("dialog", { name: "Part settings" });
};
afterEach(() => { vi.unstubAllGlobals(); localStorage.clear(); });

describe("settings of single parts", () => {
  it("no switch, and nothing sent, on a plate without any", async () => {
    const calls = await start();
    expect(theSwitch()).toBeNull();
    const body = await sent(calls);
    expect(body).not.toHaveProperty("use_part_settings");
    expect(body).not.toHaveProperty("part_settings");
  });

  it("on by default, naming the parts that differ from the plate; per-part supports wait for the plate's", async () => {
    const calls = await start(OWN);
    expect(theSwitch()).toBeChecked();
    expect(card()).toHaveTextContent("Lid");
    expect(card()).toHaveTextContent("Walls 4");
    expect(card()).toHaveTextContent("Rib: Walls 8");
    expect(card()).not.toHaveTextContent("Base");
    expect(card()).toHaveTextContent("Supports are off for the plate, so they stay off for every part");
    expect((await sent(calls)).use_part_settings).toBe(true);
  });

  it("changing the plate's walls says which parts will not follow, unless per-part settings are off", async () => {
    await start(OWN);
    const adv = async () => {
      await userEvent.click(screen.getByRole("button", { name: /^Advanced settings/ }));
      const d = screen.getByRole("dialog", { name: "Advanced settings" });
      const strength = within(d).queryByRole("button", { name: /^Strength/, expanded: false });
      if (strength) await userEvent.click(strength);
      return d;
    };
    const d = await adv();
    await userEvent.click(within(d).getByRole("button", { name: "Decrease Walls" }));
    expect(within(d).getByText("1 part keeps its own walls")).toBeInTheDocument();
    await userEvent.click(within(d).getByRole("button", { name: "Done" }));
    await userEvent.click(theSwitch()!);
    expect(within(await adv()).queryByText(/keeps its own/)).toBeNull();
  });

  it("keeps the settings of an added model while its shape is still loading (or can't be loaded)", async () => {
    const { loadFlat } = await import("../editor/parts");
    vi.mocked(loadFlat).mockImplementation(() => new Promise(() => {}));
    const ADDED = "+aaaaaaaaaaaa";
    try {
      const calls = await start({ setup: { overrides: {}, parts: [{ id: "1#0", include: true }, { id: `${ADDED}#0`, include: true, transform: h.file.parts[0].transform }] },
        part_settings: { [ADDED]: { wall_loops: 7 } } });
      const d = await tapPart("Base");
      await userEvent.click(within(d).getByRole("button", { name: "Change Walls" }));
      await userEvent.click(within(d).getByRole("button", { name: "Increase Walls" }));
      await userEvent.click(within(d).getByRole("button", { name: "Done" }));
      const want = { [ADDED]: { wall_loops: 7 }, "2": { wall_loops: 3 } };
      expect((await saved(calls)).part_settings).toEqual(want);
    } finally { vi.mocked(loadFlat).mockImplementation(async () => h.flat as never); }
  });

  it("switched off it is sent, remembered and says so", async () => {
    const calls = await start(OWN);
    await userEvent.click(theSwitch()!);
    expect(card()).not.toHaveTextContent("Walls 4");
    expect((await sent(calls)).use_part_settings).toBe(false);
    expect((await saved(calls)).use_part_settings).toBe(false);
  });

  it("tap a part: every setting starts at the plate's, a change is sent and saved", async () => {
    const calls = await start();
    const d = await tapPart("Base");
    expect(within(d).getAllByText(/^Same as plate/)).toHaveLength(4);
    // name and "Same as plate" are one block, so the button is centred against both
    expect(within(d).getByRole("button", { name: "Change Infill" }).previousElementSibling).toHaveTextContent(/^InfillSame as plate/);
    await userEvent.click(within(d).getByRole("button", { name: "Change Walls" }));
    await userEvent.click(within(d).getByRole("button", { name: "Increase Walls" }));
    await userEvent.click(within(d).getByRole("button", { name: "Change Brim" }));
    await userEvent.click(within(d).getByRole("radio", { name: "Outer only" }));
    expect(within(d).getByText("Brim width")).toBeInTheDocument();
    await userEvent.click(within(d).getByRole("button", { name: "Done" }));
    expect(screen.getByRole("button", { name: "Base settings" })).toHaveTextContent("Walls 3");
    await userEvent.click(within(screen.getByRole("dialog", { name: "Parts" })).getByRole("button", { name: "Done" }));
    const want = { "2": { wall_loops: 3, brim_type: "outer_only" } };
    expect((await sent(calls)).part_settings).toEqual(want);
    expect((await saved(calls)).part_settings).toEqual(want);
  });

  it("the designer's value shows as theirs; Same as plate takes it away; Reset brings it back", async () => {
    const calls = await start(OWN);
    const d = await tapPart("Lid");
    expect(within(d).getByText("From the designer · plate uses 2")).toBeInTheDocument();
    expect(within(d).getByRole("button", { name: "Reset" })).toBeDisabled();
    await userEvent.click(within(d).getByRole("button", { name: "Walls same as plate" }));
    expect(within(d).getByRole("button", { name: "Change Walls" })).toBeInTheDocument();
    expect((await saved(calls)).part_settings).toEqual({ "1": { wall_loops: null } });
    await userEvent.click(within(d).getByRole("button", { name: "Reset" }));
    expect(within(d).getByText("From the designer · plate uses 2")).toBeInTheDocument();
  });

  it("several parts at once: picking them does not change what will print", async () => {
    const calls = await start(OWN);
    await userEvent.click(screen.getByRole("button", { name: "Manage" }));
    await userEvent.click(screen.getByRole("button", { name: "Set several" }));
    expect(screen.getByRole("button", { name: "Pick parts first" })).toBeDisabled();
    await userEvent.click(screen.getByRole("checkbox", { name: "Pick Lid" }));
    await userEvent.click(screen.getByRole("checkbox", { name: "Pick Base" }));
    await userEvent.click(screen.getByRole("button", { name: "Settings for 2 parts" }));
    const d = screen.getByRole("dialog", { name: "Part settings" });
    expect(within(d).getByText("Mixed · plate uses 2")).toBeInTheDocument();
    await userEvent.click(within(d).getByRole("button", { name: "Change Infill" }));
    await userEvent.click(within(d).getByRole("button", { name: "Increase Infill" }));
    const body = await saved(calls);
    expect(body.part_settings).toEqual({ "1": { sparse_infill_density: 20 }, "2": { sparse_infill_density: 20 } });
    expect(body.parts).toBeNull();
  });

  it("a saved choice comes back, and Arrange is told about it", async () => {
    const calls = await start({ ...OWN, use_part_settings: true, part_settings: { "2": { brim_type: "outer_only" } } });
    expect(card()).toHaveTextContent("Brim Outer only");
    await userEvent.click(screen.getByRole("button", { name: "Arrange" }));
    await waitFor(() => expect(calls.find((c) => c.url.endsWith("/arrange"))?.body).toMatchObject({ use_part_settings: true, part_settings: { "2": { brim_type: "outer_only" } } }));
  });

  it("an added model brings its settings, says what it lost, and is left out once removed", async () => {
    const calls = await start({ part_settings: { [`+${MID}`]: { wall_loops: 7 }, "+bbbbbbbbbbbb": { wall_loops: 9 } },
      setup: { parts: [...h.file.parts.map((p) => ({ id: p.id, include: true, transform: p.transform })), { id: `+${MID}#0`, include: true, transform: h.flat.parts[0].transform }] } });
    await waitFor(() => expect(card()).toHaveTextContent("Walls 7"));
    expect(card()).toHaveTextContent("Not kept for Bar: Layer height");
    expect((await sent(calls)).part_settings).toEqual({ [`+${MID}`]: { wall_loops: 7 } });
  });

  it("copies share one setting, and the sheet says so", async () => {
    await start({ setup: { parts: [...h.file.parts.map((p) => ({ id: p.id, include: true, transform: p.transform })), { id: "2#1", include: true, transform: h.file.parts[1].transform }] } });
    const d = await tapPart("Base");
    expect(d).toHaveTextContent("All 2 copies get the same settings");
  });

  it("'Use them' takes Claude's settings for single parts too", async () => {
    const calls = await start({ ...OWN, suggested_newer: true, setup: { part_settings: { "2": { wall_loops: 9 } } }, part_settings: { "2": { wall_loops: 9 } }, suggested_part_settings: { "3": { wall_loops: 5 } } });
    await userEvent.click(screen.getByRole("button", { name: "Use them" }));
    await waitFor(() => expect(calls.some((c) => c.method === "PUT")).toBe(true));
    expect(calls.find((c) => c.method === "PUT")!.body).not.toHaveProperty("part_settings");
  });

  it("the small-parts brim names the small parts that still have none", async () => {
    const small = h.file.parts.map((p) => ({ ...p, bbox: [p.bbox[0], 50, 0, p.bbox[0] + 10, 60, 10] }));
    const { loadParts } = await import("../editor/parts");
    vi.mocked(loadParts).mockResolvedValueOnce({ ...h.file, parts: small } as never);
    await start({ parts_own: { "1": { values: { brim_type: "no_brim" }, areas: [] } } });
    expect(await screen.findByText(/Brim on: small parts/)).toBeInTheDocument();
    expect(screen.getByText("Still no brim: Lid")).toBeInTheDocument();
    await userEvent.click(theSwitch()!);
    expect(screen.queryByText(/Still no brim/)).toBeNull();
  });

  const TWO = { ...MODEL, info: { ...MODEL.info!, filaments: [{ index: 1, colour: "#ffffff", type: "PLA" }, { index: 2, colour: "#ff0000", type: "PLA" }],
    plates: [{ ...MODEL.info!.plates[0], colours: [1, 2] }] } } as Model;
  it("warns about mixed layer heights only where the plate has several colours", async () => {
    const mixed = { part_settings: { "2": { layer_height: 0.12 } } };
    await start({ ...mixed, setup: { slots: { "1": 0, "2": 1 } } }, TWO);
    expect(screen.getByText(/different layer heights/)).toBeInTheDocument();
    await userEvent.click(theSwitch()!);
    expect(screen.queryByText(/different layer heights/)).toBeNull();
  });
  it("no such warning in one colour", async () => {
    await start({ part_settings: { "2": { layer_height: 0.12 } } });
    expect(screen.queryByText(/different layer heights/)).toBeNull();
  });

  it("Edit 3D: parts of their own are tinted, and tapping the picked part opens its settings", async () => {
    await start(OWN);
    await userEvent.click(screen.getByRole("button", { name: "Edit 3D" }));
    const ed = screen.getByRole("dialog", { name: "3D editor" });
    expect(within(ed).getByTestId("plate-view")).toHaveAttribute("data-tinted", "1#0");
    expect(within(ed).getByRole("button", { name: "Lid settings" })).toHaveTextContent("Walls 4");
    await userEvent.click(within(ed).getByRole("button", { name: "tap Lid" }));
    const d = screen.getByRole("dialog", { name: "Part settings" });
    expect(within(d).getByRole("heading", { name: "Lid" })).toBeInTheDocument();
    await userEvent.click(within(d).getByRole("button", { name: "Done" }));
    expect(screen.getByRole("dialog", { name: "3D editor" })).toBeInTheDocument();
  });

  it("a value equal to the plate's says so and has no button; one that differs names the plate's", async () => {
    await start({ parts_own: { "1": { values: { wall_loops: 4, sparse_infill_density: 15 }, areas: [] } } });
    const d = await tapPart("Lid");
    expect(within(d).getByText("From the designer · same as plate")).toBeInTheDocument();
    expect(within(d).queryByRole("button", { name: "Infill same as plate" })).toBeNull();
    expect(within(d).getByRole("button", { name: "Walls same as plate" })).toHaveTextContent("Use 2");
  });

  it("a quick choice fills in walls, infill and layer height", async () => {
    const calls = await start();
    const d = await tapPart("Base");
    await userEvent.click(within(d).getByRole("button", { name: /^Fine detail/ }));
    expect(within(d).getByRole("button", { name: /^Fine detail/ })).toHaveAttribute("aria-pressed", "true");
    expect((await saved(calls)).part_settings).toEqual({ "2": { wall_loops: 3, sparse_infill_density: 15, layer_height: 0.12 } });
  });

  it("copies a part's settings to the parts picked", async () => {
    const calls = await start(OWN);
    const d = await tapPart("Lid");
    await userEvent.click(within(d).getByRole("button", { name: "Copy to other parts" }));
    const c = screen.getByRole("dialog", { name: "Copy settings" });
    expect(within(c).queryByRole("checkbox", { name: "Copy to Lid" })).toBeNull();
    await userEvent.click(within(c).getByRole("checkbox", { name: "Copy to Clip" }));
    await userEvent.click(within(c).getByRole("button", { name: "Copy to 1 part" }));
    expect(screen.queryByRole("dialog", { name: "Copy settings" })).toBeNull();
    expect((await saved(calls)).part_settings).toEqual({ "3": { wall_loops: 4, supports: false } });
  });
});
