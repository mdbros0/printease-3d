export interface Slot {
  canvas_id: number; tray_id: number; material: string; name: string; color: string; status: number;
}

export interface PrinterState {
  online: boolean; state: string; sub_state: number | null; progress: number | null;
  filename: string | null; layer: number | null; total_layers: number | null;
  remaining_s: number | null; finish_at: string | null;
  nozzle_c: number | null; nozzle_target: number | null; bed_c: number | null; bed_target: number | null;
  chamber_c: number | null; fans: Record<string, number>; speed_mode: number | null;
  light_on: boolean | null; canvas: Slot[]; active_tray: [number, number] | null;
  /** set while the printer is off: `canvas` is then the slots as last read, at this local time */
  canvas_seen?: string | null;
  homed_axes: string; thumbnail_url: string | null; errors: number[]; reason_code: number | null;
  extruder_mm: number | null;
  filament_detected: boolean | null; auto_refill?: boolean | null;
}

export const SPEED_MODES = ["Silent", "Balanced", "Sport", "Ludicrous"];
export interface Caps { max_nozzle_c: number; max_bed_c: number; max_jog_mm: number; power?: boolean; version?: string; update?: { version: string; error: string } | null; checked?: number | null; can_update?: boolean }
