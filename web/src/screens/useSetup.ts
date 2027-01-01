import { useCallback, useEffect, useRef, useState } from "react";
import {
  getDefaults, getPresetValues, getSettingsSpec, putSetup, type PartEdit, type PartEdits, type PartOwn, type Preset, type SettingsSpec, type SettingValues, type Setup,
} from "../library";
import { api } from "../api";
import { diffOverrides } from "../settings";

/** What the screen edits and the server keeps per model and plate (spec 5.2). `overrides` holds the user's explicit values. */
export interface SetupValues {
  process: string; overrides: SettingValues; slots: Record<number, number>; colourMode: "multi" | "single";
  singleSlot: number | null; parts: PartEdit[] | null; bedLevel: boolean;
  plateType: "textured" | "smooth";
  orient: boolean; // OrcaSlicer's auto-orient (STL files only)
  profiles: Record<number, string>; // slot (tray) -> filament profile picked by hand; absent = automatic
  keepMarks: boolean; // use the designer's painted supports, blockers and enforcers
  useDesigner: boolean; // apply the 3MF designer's settings under the user's own
  usePartSettings: boolean; // settings of single parts, the designer's and the user's
  partSettings: PartEdits; // the user's, by part id
}

const BED_KEY = "printhub.start.bed_level"; // StartConfirm's remembered choice, the default for a plate with no saved setup
const EMPTY: SetupValues = { process: "", overrides: {}, slots: {}, colourMode: "multi", singleSlot: null, parts: null, bedLevel: true, plateType: "textured", orient: false, profiles: {}, keepMarks: true, useDesigner: true, usePartSettings: true, partSettings: {} };
export const SAVE_DELAY_MS = 800;

/** What a setting is before the user touches it: the preset, with the designer's choices on top when switched on. */
export const baseValues = (preset: SettingValues, designer: SettingValues, use: boolean): SettingValues =>
  (use ? { ...preset, ...designer } : preset);

export function setupBody(v: SetupValues, preset: SettingValues): Setup {
  return {
    ...(v.useDesigner ? {} : { use_designer: false }),
    ...(v.keepMarks ? {} : { keep_support_marks: false }),
    ...(v.usePartSettings ? {} : { use_part_settings: false }),
    ...(Object.keys(v.partSettings).length ? { part_settings: v.partSettings } : {}),
    process: v.process, overrides: diffOverrides(v.overrides, preset),
    slots: Object.fromEntries(Object.entries(v.slots).map(([t, s]) => [String(t), s])),
    colour_mode: v.colourMode, single_slot: v.singleSlot, parts: v.parts, bed_level: v.bedLevel, plate_type: v.plateType, orient: v.orient,
    profiles: Object.fromEntries(Object.entries(v.profiles).map(([t, n]) => [String(t), n])),
  };
}

const fromSetup = (s: Setup | null | undefined): Partial<SetupValues> => ({
  slots: Object.fromEntries(Object.entries(s?.slots ?? {}).map(([t, n]) => [Number(t), n])),
  colourMode: s?.colour_mode ?? "multi", singleSlot: s?.single_slot ?? null, parts: s?.parts ?? null,
  profiles: Object.fromEntries(Object.entries(s?.profiles ?? {}).map(([t, n]) => [Number(t), n])),
  ...(typeof s?.bed_level === "boolean" ? { bedLevel: s.bed_level } : {}),
  ...(s?.orient === true ? { orient: true } : {}),
  ...(s?.keep_support_marks === false ? { keepMarks: false } : {}),
  ...(s?.use_designer === false ? { useDesigner: false } : {}),
  ...(s?.plate_type === "smooth" || s?.plate_type === "textured" ? { plateType: s.plate_type } : {}),
});

/** Loads defaults + spec + preset values for a plate, holds its editable setup and saves it (debounced). */
export function useSetup(modelId: string, plate: number) {
  const [error, setError] = useState("");
  const [saveError, setSaveError] = useState("");
  const [savedAt, setSavedAt] = useState(0);
  const [ready, setReady] = useState(false);
  const [spec, setSpec] = useState<SettingsSpec>({ groups: [], settings: [] });
  const [processes, setProcesses] = useState<string[]>([]);
  const [preset, setPreset] = useState<{ process: string; values: SettingValues }>({ process: "", values: {} });
  const [values, setValues] = useState<SetupValues>(EMPTY);
  const [suggestedNewer, setSuggestedNewer] = useState(false);
  const [designer, setDesigner] = useState<SettingValues>({});
  const [partsOwn, setPartsOwn] = useState<Record<string, PartOwn>>({});
  const suggestedParts = useRef<PartEdits>({});
  const base = baseValues(preset.values, designer, values.useDesigner);
  const dirty = useRef(false);
  const latest = useRef({ values, preset, base, designer });
  latest.current = { values, preset, base, designer };

  useEffect(() => {
    let live = true;
    dirty.current = false;
    setReady(false); setError("");
    Promise.all([
      getDefaults(modelId, plate), getSettingsSpec(),
      api<{ process: string[] }>("/api/library/presets").then((r) => (Array.isArray(r.process) ? r.process : []), () => [] as string[]),
    ]).then(([d, sp, procs]) => {
      if (!live) return;
      setSpec({ groups: sp.groups ?? [], settings: sp.settings ?? [] });
      setProcesses(procs);
      setPreset({ process: d.process ?? "", values: d.preset_values ?? {} });
      const bed = localStorage.getItem(BED_KEY) !== "0";
      const theirs = d.designer_overrides ?? {};
      setDesigner(theirs);
      setPartsOwn(d.parts_own ?? {});
      suggestedParts.current = d.suggested_part_settings ?? {};
      // the user's own values: saved ones, else what the server suggests beyond the preset
      const mine = d.setup?.overrides ?? diffOverrides(d.overrides ?? {}, d.preset_values ?? {});
      const saved = fromSetup(d.setup);
      setValues({ ...EMPTY, bedLevel: bed, ...saved, usePartSettings: d.use_part_settings ?? true, partSettings: d.part_settings ?? {}, process: d.process ?? "",
        overrides: diffOverrides(mine, baseValues(d.preset_values ?? {}, theirs, saved.useDesigner ?? true)) });
      setSuggestedNewer(!!d.suggested_newer);
      setReady(true);
    }, (e: Error) => live && setError(e.message));
    return () => { live = false; };
  }, [modelId, plate]);

  // the preset's own values follow the chosen process
  useEffect(() => {
    if (!ready || !values.process || values.process === preset.process) return;
    let live = true;
    getPresetValues(values.process).then((r) => live && setPreset({ process: r.process, values: r.values ?? {} }),
      (e: Error) => live && setError(e.message));
    return () => { live = false; };
  }, [ready, values.process, preset.process]);

  // debounced save; a pending save is sent when the screen closes
  const send = useCallback(() => {
    if (!dirty.current) return Promise.resolve();
    dirty.current = false;
    const { values: v, base: b } = latest.current;
    return putSetup(modelId, plate, setupBody(v, b)).then(() => { setSaveError(""); setSavedAt(Date.now()); }, (e: Error) => setSaveError(`Could not save these settings: ${e.message}`));
  }, [modelId, plate]);
  useEffect(() => {
    if (!dirty.current) return;
    const t = setTimeout(send, SAVE_DELAY_MS);
    return () => clearTimeout(t);
  }, [values, preset, send]);
  useEffect(() => () => void send(), [send]);

  const patch = useCallback((p: Partial<SetupValues>) => { dirty.current = true; setValues((v) => ({ ...v, ...p })); }, []);
  const setOverride = useCallback((id: string, value: unknown) => {
    dirty.current = true; setValues((v) => ({ ...v, overrides: { ...v.overrides, [id]: value } }));
  }, []);
  const reset = useCallback(() => patch({ overrides: {} }), [patch]);
  const applyPreset = useCallback((p: Preset) => patch({ process: p.process, overrides: { ...p.overrides } }), [patch]);

  /** "Use them": drop the saved process and overrides (the server then falls back to Claude's suggestion), keep the rest. */
  const useSuggested = useCallback(async () => {
    const v = latest.current.values;
    const { process: _p, overrides: _o, part_settings, use_part_settings, ...rest } = setupBody(v, latest.current.base);
    dirty.current = false;
    try {
      // the user's settings of single parts stay when the suggestion has none
      const keep = Object.keys(suggestedParts.current).length ? {}
        : { ...(use_part_settings === false ? { use_part_settings } : {}), ...(part_settings ? { part_settings } : {}) };
      await putSetup(modelId, plate, { ...rest, ...keep });
      const d = await getDefaults(modelId, plate);
      setPreset({ process: d.process, values: d.preset_values ?? {} });
      setValues((cur) => ({ ...cur, process: d.process, overrides: diffOverrides(d.overrides ?? {}, d.preset_values ?? {}),
        usePartSettings: d.use_part_settings ?? true, partSettings: d.part_settings ?? {} }));
      setDesigner(d.designer_overrides ?? {});
      setSuggestedNewer(false);
    } catch (e) {
      setError((e as Error).message);
    }
  }, [modelId, plate]);

  return { ready, error, saveError, savedAt, spec, processes, preset: preset.values, base, designer, partsOwn, values, flush: send, patch, setOverride, reset, applyPreset, suggestedNewer, useSuggested };
}
