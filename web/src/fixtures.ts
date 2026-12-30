import type { PrinterState } from "./types";

export const PRINTING: PrinterState = {
  online: true, state: "printing", sub_state: 2075, progress: 42, filename: "tag v2.gcode",
  layer: 12, total_layers: 80, remaining_s: 1260, finish_at: "2026-12-06T23:41:00-05:00",
  nozzle_c: 215.2, nozzle_target: 215, bed_c: 54.8, bed_target: 55, chamber_c: 31.0,
  fans: { fan: 100, aux_fan: 40, box_fan: 0 }, speed_mode: 1, light_on: true,
  canvas: [
    { canvas_id: 0, tray_id: 0, material: "PLA", name: "Unveil Matte", color: "#FFFFFF", status: 1 },
    { canvas_id: 0, tray_id: 1, material: "PLA", name: "Unveil Matte", color: "#000000", status: 1 },
    { canvas_id: 0, tray_id: 2, material: "PLA", name: "Unveil Matte", color: "#F72221", status: 1 },
    { canvas_id: 0, tray_id: 3, material: "PLA", name: "Unveil Matte", color: "#898989", status: 1 },
  ],
  active_tray: [0, 3], homed_axes: "xyz", thumbnail_url: "/api/files/tag%20v2.gcode/thumbnail",
  errors: [], reason_code: null, extruder_mm: null, filament_detected: true,
};

export const IDLE: PrinterState = {
  ...PRINTING, state: "idle", sub_state: 0, progress: 0, filename: null, layer: null, total_layers: null,
  remaining_s: null, finish_at: null, nozzle_target: 0, bed_target: 0, thumbnail_url: null,
};

export const OFFLINE: PrinterState = { ...IDLE, online: false, state: "offline" };
