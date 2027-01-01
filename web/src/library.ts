import { ApiError, api, uploadForm } from "./api";

/** Mirrors the backend library dicts (src/printhub/library). */
export interface Filament { index: number; colour: string | null; type: string }
export interface Plate {
  index: number; name: string; objects: string[]; colours: number[]; missing_colours: number[]; thumbnail: string | null;
  /** the designer painted supports, or placed support blockers or enforcers, on this plate */
  support_marks?: boolean | null;
}
export interface ModelInfo {
  kind: string; app: string; filaments: Filament[]; plates: Plate[]; colours_known: boolean;
  designer?: Record<string, string>; object_settings?: Record<string, string[]>;
}
export interface Model {
  id: string; name: string; source: string; source_url: string | null; ext: string; created: string;
  status: "reading" | "ready" | "failed"; error: string | null; info: ModelInfo | null;
}
export interface SliceRow {
  id: string; model_id: string; plate: number; settings: Record<string, unknown> | null;
  status: string; error: string | null; stats: Record<string, unknown> | null; tool_trays: unknown;
  layout_changed: boolean; printer_filename: string | null; created: string; finished: string | null;
  /** Progress of a queued/running slice; null once it has finished. */
  live?: SliceLive | null;
}
export interface SliceLive { stage: string; progress: number; eta_s: number | null; queue_pos: number | null }

export interface SettingSpec {
  id: string; group: string; label: string; kind: "stepper" | "choice" | "toggle"; unit: string;
  min: number | null; max: number | null; step: number | null; choices: [string, string][];
  /** small text under the label */
  help?: string;
}
export interface SettingsSpec { groups: [string, string][]; settings: SettingSpec[] }
export type SettingValues = Record<string, unknown>;

/** One part of a plate in a slice request (backend library/edits.validate_parts). */
/** `colour` (1-based filament number) is only for parts of another model added to the plate. */
export interface PartEdit { id: string; include: boolean; transform?: number[] | null; colour?: number }
/** Mirrors library/parts.PartInfo. transform is 4x4 row-major, translation in the last row. */
export interface PartInfo {
  id: string; object_id: string; name: string; colours: number[]; transform: number[]; bbox: number[]; tris: number;
}

/** A plate's saved setup (library/presets.validate_setup); every key optional. */
export interface Setup {
  process?: string; overrides?: SettingValues; slots?: Record<string, number>; colour_mode?: "multi" | "single";
  single_slot?: number | null; parts?: PartEdit[] | null; bed_level?: boolean; plate_type?: "textured" | "smooth"; orient?: boolean; profiles?: Record<string, string>;
  use_designer?: boolean; keep_support_marks?: boolean; use_part_settings?: boolean; part_settings?: PartEdits;
}
export interface SavedSetup { setup: Setup; updated: string }

/** What the designer set on one part (an object of the plate) and on areas inside it. */
export interface PartOwn { values: SettingValues; areas: { name: string; kind: "mesh" | "modifier"; values: SettingValues }[] }
/** The user's settings per part id (`+<model>` for an added model); null: same as the plate. */
export type PartEdits = Record<string, SettingValues>;
/** Part settings as a slice, a saved setup and Arrange send them. */
export interface PartSettingsChoice { use_part_settings?: boolean; part_settings?: PartEdits }

export interface Preset { id: number; name: string; process: string; overrides: SettingValues; created: string }

export interface Defaults {
  process: string; overrides: SettingValues; preset_values: SettingValues; setup: Setup | null;
  suggested_newer: boolean; designer: Record<string, string>;
  /** the 3MF designer's own choices, as overrides (empty for STL files) */
  designer_overrides?: SettingValues;
  /** settings of single parts: the designer's, the plate's choice, and Claude's suggestion */
  parts_own?: Record<string, PartOwn>; use_part_settings?: boolean; part_settings?: PartEdits; suggested_part_settings?: PartEdits;
}

export interface SliceRequest extends PartSettingsChoice {
  plate?: number; process?: string; overrides?: SettingValues; slots?: Record<string, number>;
  arrange?: boolean; parts?: PartEdit[] | null; bed_level?: boolean; plate_type?: "textured" | "smooth"; orient?: boolean; profiles?: Record<string, string>;
  keep_support_marks?: boolean;
}

export const listModels = () => api<Model[]>("/api/library/models");

export interface DeleteManyResult { deleted: string[]; skipped: { id: string; reason: string }[]; missing: string[] }
export const deleteModels = (ids: string[]) =>
  api<DeleteManyResult>("/api/library/models/delete", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ids }) });

export function uploadModel(file: File, onProgress?: (fraction: number) => void): Promise<{ model: Model; duplicate: boolean }> {
  const form = new FormData();
  form.append("file", file, file.name);
  return uploadForm("/api/library/upload", form, onProgress);
}

/** Colours of the filaments plate 1 uses, in order, for the card's dots. */
export function plateColours(m: Model, plate = 1): string[] {
  const info = m.info;
  const p = info?.plates.find((x) => x.index === plate) ?? info?.plates[0];
  if (!info || !p) return [];
  return p.colours.map((i) => info.filaments.find((f) => f.index === i)?.colour).filter((c): c is string => !!c);
}

const enc = encodeURIComponent;
const plateUrl = (modelId: string, plate: number) => `/api/library/models/${enc(modelId)}/plates/${plate}`;

export const getSettingsSpec = () => api<SettingsSpec>("/api/settings/spec");
export const getPresetValues = (process: string) =>
  api<{ process: string; values: SettingValues }>(`/api/settings/preset-values?process=${enc(process)}`);

export const listPresets = () => api<Preset[]>("/api/settings/presets");
export const createPreset = (name: string, process: string, overrides: SettingValues) =>
  api<Preset>("/api/settings/presets", { method: "POST", json: { name, process, overrides } });
export const renamePreset = (id: number, name: string) =>
  api<Preset>(`/api/settings/presets/${id}`, { method: "PATCH", json: { name } });
export const deletePreset = (id: number) => api<{ ok: boolean }>(`/api/settings/presets/${id}`, { method: "DELETE" });

/** Resolves null when the plate has no saved setup (404). */
export const getSetup = (modelId: string, plate: number) =>
  api<SavedSetup>(`${plateUrl(modelId, plate)}/setup`).catch((e) => {
    if (e instanceof ApiError && e.status === 404) return null;
    throw e;
  });
export const putSetup = (modelId: string, plate: number, setup: Setup) =>
  api<SavedSetup>(`${plateUrl(modelId, plate)}/setup`, { method: "PUT", json: setup });

export const getDefaults = (modelId: string, plate: number) =>
  api<Defaults>(`/api/library/models/${enc(modelId)}/defaults?plate=${plate}`);

export const startSlice = (modelId: string, req: SliceRequest) =>
  api<SliceRow>(`/api/library/models/${enc(modelId)}/slices`, { method: "POST", json: req });
export const getSlice = (sliceId: string) => api<SliceRow>(`/api/slices/${enc(sliceId)}`);
export const cancelSlice = (sliceId: string) =>
  api<{ cancelled: boolean }>(`/api/slices/${enc(sliceId)}/cancel`, { method: "POST" });
export const toolpathUrl = (sliceId: string) => `/api/slices/${enc(sliceId)}/toolpath`;
export const gcodeUrl = (sliceId: string) => `/api/slices/${enc(sliceId)}/gcode`;

/** Binary parts file of a plate (parsing it is the editor's job). */
export const partsUrl = (modelId: string, plate: number) => `${plateUrl(modelId, plate)}/parts`;
export const marksUrl = (modelId: string, plate: number) => `${plateUrl(modelId, plate)}/marks`;
/** The marks of a model added to a plate as one part. */
export const flatMarksUrl = (modelId: string) => `/api/library/models/${encodeURIComponent(modelId)}/flat/marks`;
export const arrangeParts = (modelId: string, plate: number, parts: PartEdit[], choice: PartSettingsChoice = {}) =>
  api<{ parts: PartEdit[]; unplaced?: string[] }>(`${plateUrl(modelId, plate)}/arrange`, { method: "POST", json: { parts, ...choice } });
/** Every setting in the designer's file that is not used, by part or "Whole model". */
export interface Dropped { where: string; names: string[] }
export const getDropped = (modelId: string) => api<{ dropped?: Dropped[] }>(`/api/library/models/${enc(modelId)}/dropped`);

export interface FilamentProfile { name: string; material: string; nozzle: number | null; bed: number | null; bed_smooth?: number | null; own: boolean; mine?: boolean }
export interface FilamentList { profiles: FilamentProfile[]; auto: Record<string, string> }
export const getFilaments = () => api<FilamentList>("/api/library/filaments");

/** One entry of the slicing queue: the running slice first, then those waiting in order. */
export interface ActiveSlice { id: string; model_id: string; model_name: string; plate: number; status: string; created: string; live: SliceLive }
export const listActiveSlices = () => api<ActiveSlice[]>("/api/slices/active");
/** A combine that runs (next to any slice) or waits for the one before it; `model_id` and `plate` are its first plate. */
export interface CombineJob { id: string; name: string; running: boolean; plates: number; model_id: string; plate: number }
export const listCombining = () => api<CombineJob[]>("/api/library/combining");

export interface FilamentField { id: string; label: string; unit: string; min: number; max: number; step: number; warn: number | null }
export interface FilamentEdit {
  name: string; user: boolean; stock: string | null; copy_name: string; fields: FilamentField[];
  values: Record<string, number | null>; stock_values: Record<string, number | null> | null;
}
const FC = "/api/library/filament-copies";
export const getFilamentEdit = (name: string) => api<FilamentEdit>(`/api/library/filaments/edit?name=${encodeURIComponent(name)}`);
export const createFilamentCopy = (base: string, name: string, values: Record<string, number>, note = "") =>
  api<FilamentEdit>(FC, { method: "POST", json: note ? { base, name, values, note } : { base, name, values } });
export const updateFilamentCopy = (name: string, values: Record<string, number>, note = "") =>
  api<FilamentEdit>(FC, { method: "PUT", json: note ? { name, values, note } : { name, values } });
export interface CalibrationEntry { id: number; key: string; value: number; note: string; on_date: string }
export const getCalibrationLog = (name: string) =>
  api<CalibrationEntry[]>(`/api/library/filaments/calibration?name=${encodeURIComponent(name)}`);
export const resetFilamentCopy = (name: string) => api<FilamentEdit>(`${FC}/reset`, { method: "POST", json: { name } });
export const renameFilamentCopy = (name: string, new_name: string) => api<FilamentEdit>(FC, { method: "PATCH", json: { name, new_name } });
export const deleteFilamentCopy = (name: string) => api<{ ok: boolean }>(`${FC}?name=${encodeURIComponent(name)}`, { method: "DELETE" });

export interface ImportResult { added: number; renamed: number; skipped: number; problems: string[]; spools?: number; history?: number }
export const exportPresets = () => api<unknown>("/api/settings/export");
export const importPresets = (file: unknown) => api<ImportResult>("/api/settings/import", { method: "POST", json: file });
