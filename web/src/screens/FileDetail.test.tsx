import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { FileDetail } from "./FileDetail";
import { IDLE, PRINTING } from "../fixtures";
import { mockApi } from "../testing";
import type { FileEntry } from "./StartConfirm";

const FILE: FileEntry = {
  filename: "dragon.gcode", size: 2_400_000, print_time: 3600, total_filament_used: 12.7, layer: 98,
  create_time: 1765000000, total_print_times: 2, last_print_time: 1765100000,
  thumbnail_url: "/api/files/dragon.gcode/thumbnail",
  color_map: [{ t: 0, color: "#FFFFFF", name: "PLA" }, { t: 1, color: "#000000", name: "PLA" }],
};
const SETTINGS = { settings: {
  print_settings_id: "0.20 Balanced", layer_height: "0.2", wall_loops: "3", sparse_infill_density: "15%",
  sparse_infill_pattern: "gyroid", enable_support: "0", brim_type: "auto_brim", nozzle_temperature: "220",
  curr_bed_type: "Textured PEI Plate", bed_temperature: "55", filament_settings_id: "Elegoo PLA @ECC2" } };
const URL = "/api/files/dragon.gcode/settings";
afterEach(() => vi.unstubAllGlobals());

function show(status = IDLE, extra: Partial<Parameters<typeof FileDetail>[0]> = {}) {
  return render(<FileDetail file={FILE} status={status} onBack={() => {}} onPrint={() => {}} onDelete={() => {}} {...extra} />);
}

describe("FileDetail", () => {
  it("shows time, grams, layers and colours with slots", () => {
    mockApi();
    show();
    expect(screen.getByRole("heading", { name: "dragon" })).toBeInTheDocument();
    expect(screen.getByText("dragon.gcode")).toBeInTheDocument();   // the exact name, under File
    expect(screen.getByText(/1h/)).toBeInTheDocument();
    expect(screen.getByText("12.7 g")).toBeInTheDocument();
    expect(screen.getByText("98 layers")).toBeInTheDocument();
    expect(screen.getByText("2.4 MB")).toBeInTheDocument();
    expect(screen.getByText("Printed 2 times")).toBeInTheDocument();
    expect(screen.getByText("Slot 1")).toBeInTheDocument();   // white -> white tray 0
    expect(screen.getByText("Slot 2")).toBeInTheDocument();   // black -> black tray 1
  });

  it("show settings fetches and lists them", async () => {
    const calls = mockApi({ [`GET ${URL}`]: { body: SETTINGS } });
    show();
    expect(calls.some((c) => c.url.startsWith(URL))).toBe(false);
    await userEvent.click(screen.getByRole("button", { name: "Show settings" }));
    expect(await screen.findByText("0.2 mm")).toBeInTheDocument();
    // the file's size and upload time version the server's cache (file replaced outside PrintEase 3D)
    expect(calls.map((c) => c.url)).toContain(`${URL}?size=2400000&create_time=1765000000`);
    expect(screen.getByText("Layer height")).toBeInTheDocument();
    expect(screen.getByText("15% gyroid")).toBeInTheDocument();
    expect(screen.getByText("220 °C")).toBeInTheDocument();
    expect(screen.getByText("55 °C · Textured PEI Plate")).toBeInTheDocument();
    expect(screen.getByText("0.20 Balanced")).toBeInTheDocument();
    expect(screen.getByText("Off")).toBeInTheDocument();       // supports
    expect(screen.getByText("Walls").nextSibling).toHaveTextContent("3");
    expect(screen.queryByRole("button", { name: "Show settings" })).toBeNull();
  });

  it("no settings in file says so", async () => {
    mockApi({ [`GET ${URL}`]: { body: { settings: {} } } });
    show();
    await userEvent.click(screen.getByRole("button", { name: "Show settings" }));
    expect(await screen.findByText("No settings found in this file")).toBeInTheDocument();
  });

  it("settings button disabled while printing", () => {
    const calls = mockApi();
    show(PRINTING);
    expect(screen.getByRole("button", { name: "Show settings" })).toBeDisabled();
    expect(screen.getByText("Available when the printer isn't printing")).toBeInTheDocument();
    expect(calls.some((c) => c.url === URL)).toBe(false);
  });

  it("settings error is shown and button usable again", async () => {
    mockApi({ [`GET ${URL}`]: { status: 502, body: { detail: "printer did not answer" } } });
    show();
    await userEvent.click(screen.getByRole("button", { name: "Show settings" }));
    expect(await screen.findByRole("alert")).toHaveTextContent("printer did not answer");
    expect(screen.getByRole("button", { name: "Show settings" })).toBeEnabled();
  });

  it("object map loads on demand with the file version and no exclude control", async () => {
    const calls = mockApi({ "GET /api/files/dragon.gcode/objects": { body: { labelled: true, bed: [256, 256], total_layers: 98, layer: null, printing: [],
      objects: [{ id: 1, name: "dragon", center: [100, 100], polygon: [[90, 90], [110, 90], [110, 110]], layers: [[1, 98]] }] } } });
    show();
    expect(calls).toHaveLength(0);
    await userEvent.click(screen.getByRole("button", { name: "Show object map" }));
    expect(await screen.findByTestId("obj-1")).toBeInTheDocument();
    expect(calls[0].url).toBe("/api/files/dragon.gcode/objects?size=2400000&create_time=1765000000");
    expect(screen.queryByRole("button", { name: /exclude/i })).toBeNull();
  });

  it("print, delete and back call their handlers", async () => {
    mockApi();
    const onPrint = vi.fn(), onDelete = vi.fn(), onBack = vi.fn();
    show(IDLE, { onPrint, onDelete, onBack });
    await userEvent.click(screen.getByRole("button", { name: "Print" }));
    await userEvent.click(screen.getByRole("button", { name: "Delete" }));
    await userEvent.click(screen.getByRole("button", { name: "Back" }));
    await waitFor(() => expect(onBack).toHaveBeenCalled());
    expect(onPrint).toHaveBeenCalled();
    expect(onDelete).toHaveBeenCalled();
  });
});
