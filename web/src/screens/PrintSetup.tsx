import { useEffect, useMemo, useRef, useState, type ReactNode } from "react";
import { autoSliceOn } from "../autoslice";
import { Box, Check, ChevronRight, LayoutGrid, ListChecks, LoaderCircle, Scissors, SlidersHorizontal, Wrench, Grid3x3, RotateCw, Paintbrush } from "lucide-react";
import { AdvancedSheet } from "../components/AdvancedSheet";
import { ActionBar, Banner, Button, CARD, FIELD, ICON, ICON_SM, LABEL, pillPrimary, SectionHeading, Segmented, Toggle } from "../components/ui";
import { fileTools } from "../colourPlan";
import { asksForSupport, loadFlat, loadMarks, loadParts, namedParts, type Marks, type PartsFile } from "../editor/parts";
import { AddModelSheet } from "../editor/AddModelSheet";
import { Editor } from "../editor/Editor";
import { PartsSheet } from "../editor/PartsSheet";
import { addModelEntry, copyGroups, modelOf, objectOf, removeModel, resetCopies, setCopyCount, withCopies } from "../editor/copies";
import { PartSettingsSheet } from "../editor/PartSettingsSheet";
import { PlateView, type PartEdit as PlateEdit } from "../editor/PlateView";
import {
  arrangeParts, flatMarksUrl, marksUrl, partsUrl, startSlice, type Model, type PartEdit, type PartOwn, type SliceRequest, type SliceRow,
} from "../library";
import { api } from "../api";
import { useAway } from "../away";
import { anySmall, changesText, countOverrides, diffOverrides, effective, groupSummary, hiddenSettings, processChoices, SMALL_BRIM_MM, SMALL_PART_MM } from "../settings";
import type { PrinterState } from "../types";
import { useDesktop } from "../useDesktop";
import { FilamentProfiles } from "../components/FilamentProfiles";
import { ColourSlots, useSlotPlan } from "./ColourSlots";
import { useSetup } from "./useSetup";
import { DesignerSettings } from "../components/DesignerSettings";
import { PartSettingsCard } from "../components/PartSettingsCard";
import { areasOf, differences, differing, editsFor, hasSupportValues, partValues } from "../partSettings";

const same = (a: number[], b: number[]) => a.length === b.length && a.every((v, i) => Math.abs(v - b[i]) < 1e-6);

/** A quiet "Saved" that appears for two seconds after the setup is stored. */
function SavedHint({ at }: { at: number }) {
  const [show, setShow] = useState(false);
  useEffect(() => {
    if (!at) return;
    setShow(true);
    const t = setTimeout(() => setShow(false), 2000);
    return () => clearTimeout(t);
  }, [at]);
  return <p role="status" className={`-mb-3 flex h-4 items-center justify-end gap-1 text-xs text-faint transition-opacity ${show ? "opacity-100" : "opacity-0"}`}>{show ? <><Check {...ICON_SM} />Saved</> : ""}</p>;
}

/** `wrap`: a sentence under the title that must be readable in full on a phone. */
function Row({ icon, title, sub, wrap, onOpen, trailing }: { wrap?: boolean; icon: ReactNode; title: string; sub: string; onOpen?: () => void; trailing?: ReactNode }) {
  const body = (
    <>
      <span className="grid h-10 w-10 shrink-0 place-items-center rounded-full bg-raised text-muted">{icon}</span>
      <span className="min-w-0 flex-1 text-left">
        <span className="block text-sm font-semibold">{title}</span>
        <span className={`block text-xs text-muted ${wrap ? "" : "truncate"}`}>{sub}</span>
      </span>
    </>
  );
  return (
    <div className="flex min-h-14 items-center gap-3 rounded-[16px] bg-raised/50 px-3">
      {onOpen
        ? <button type="button" aria-label={/settings$/i.test(title) ? title : `${title} settings`} onClick={onOpen} className="flex min-h-14 min-w-0 flex-1 items-center gap-3">{body}</button>
        : <div className={`flex min-h-14 min-w-0 flex-1 items-center gap-3 ${wrap ? "py-2.5" : ""}`}>{body}</div>}
      {trailing}
    </div>
  );
}

export function PrintSetup({ model, plate, status, onSliced, together, onTogether, onOpenModel }: {
  onOpenModel?: (id: string) => void;
  model: Model; plate: number; status: PrinterState | null; onSliced: (slice: SliceRow) => void;
  /** Other models to put on this plate as soon as it opens ("Print together"). */
  together?: { id: string; name: string }[]; onTogether?: () => void;
}) {
  const info = model.info!;
  const isStl = info.kind === "stl"; // a 3MF's plates are already laid out; only an STL is auto-oriented
  const plateInfo = info.plates.find((p) => p.index === plate) ?? info.plates[0];
  const desktop = useDesktop();
  const setup = useSetup(model.id, plate);
  const { values, spec, preset, base, designer } = setup;
  const plan = useSlotPlan(info, plateInfo, status, values.slots, values.colourMode, values.singleSlot);
  const filamentColours = useMemo(
    () => Object.fromEntries(fileTools(info, plateInfo).map((t) => [t.t, t.color])), [info, plateInfo]);

  const [baseFile, setFile] = useState<PartsFile | null>(null);
  const [added, setAdded] = useState<Record<string, PartsFile>>({});   // other models on this plate: model id -> its one-part display file
  const file = useMemo(() => baseFile && withCopies(baseFile, values.parts, added), [baseFile, values.parts, added]);
  const [adding, setAdding] = useState<{ open: boolean; busy?: string; error?: string }>({ open: false });
  const [fit, setFit] = useState<{ placed: number; total: number } | null>(null);
  const [wantArrange, setWantArrange] = useState(false);
  const [sheet, setSheet] = useState<{ group?: string } | null>(null);
  const [parts, setParts] = useState(false);
  const [editing, setEditing] = useState<string | null>(null);
  const [setting, setSetting] = useState<string[] | null>(null);   // the parts whose own settings are open
  const [busy, setBusy] = useState(false);
  const [arranging, setArranging] = useState(false);
  const [splitting, setSplitting] = useState({ busy: false, error: "" });
  const [error, setError] = useState("");

  const [partsFailed, setPartsFailed] = useState(false);
  const [partsTry, setPartsTry] = useState(0);
  useEffect(() => {
    let live = true;
    setFile(null); setPartsFailed(false);
    loadParts(partsUrl(model.id, plate)).then((f) => live && setFile(namedParts(f, model.name)),
      (err) => { console.error("parts failed", err); if (live) setPartsFailed(true); });
    return () => { live = false; };
  }, [model.id, plate, partsTry]);

  useEffect(() => {   // a saved plate that has other models on it: fetch their meshes again
    const want = [...new Set((values.parts ?? []).map((e) => modelOf(e.id)).filter((m): m is string => !!m && !added[m]))];
    let live = true;
    for (const m of want) loadFlat(m).then((f) => live && setAdded((a) => (a[m] ? a : { ...a, [m]: namedParts(f, f.parts[0]?.name ?? "") })), () => {});
    return () => { live = false; };
  }, [values.parts, added]);

  const edits = useMemo(() => {
    const out: Record<string, PlateEdit> = {};
    for (const p of file?.parts ?? []) {
      const e = values.parts?.find((x) => x.id === p.id);
      out[p.id] = { include: e?.include ?? true, transform: e?.transform ?? p.transform };
    }
    return out;
  }, [file, values.parts]);
  const usedTrays = [...new Set(Object.values(plan.slots as Record<string, number>))].sort();
  const copied = !!file && !!baseFile && file.parts.length > baseFile.parts.length;
  const edited = copied || (file?.parts ?? []).some((p) => !edits[p.id].include || !same(edits[p.id].transform, p.transform));
  const included = Object.values(edits).filter((e) => e.include).length;
  const smallPlate = !!file && anySmall(file.parts.filter((p) => edits[p.id]?.include).map((p) => p.bbox));
  // a plate with any small part gets a 3 mm brim, once, unless the brim was already chosen (by the user or a saved setup)
  useEffect(() => {
    if (!setup.ready || !smallPlate || "brim_type" in values.overrides) return;
    setup.patch({ overrides: { ...values.overrides, brim_type: "outer_only", brim_width: SMALL_BRIM_MM } });
  }, [setup.ready, smallPlate]); // eslint-disable-line react-hooks/exhaustive-deps

  const eff = effective(values.overrides, base);
  // "Painted only" with the painted supports switched off: the slicer makes automatic ones
  const noPaint = !values.keepMarks && eff.support_coverage === "painted";
  if (noPaint) eff.support_coverage = "auto";
  const n = countOverrides(values.overrides, base);
  const presetLayer = setup.preset.layer_height;
  const layerChanged = presetLayer != null && eff.layer_height != null && Math.abs(Number(eff.layer_height) - Number(presetLayer)) > 1e-6;
  const undoLayer = () => {
    if (base.layer_height === presetLayer) {
      const { layer_height: _l, ...rest } = values.overrides;
      setup.patch({ overrides: rest });
    } else setup.setOverride("layer_height", presetLayer);   // the designer's own layer height is under it: set the preset's back
  };
  const smallIds = new Set((file?.parts ?? []).filter((p) => edits[p.id]?.include && anySmall([p.bbox])).map((p) => objectOf(p.id)));
  const brimOn = eff.brim_type === "outer_only" && Number(eff.brim_width) === SMALL_BRIM_MM;
  const supportsOn = !!eff.supports;

  // Settings of single parts: the designer's (an added model brings its own) and the user's, for the parts of this plate only.
  const groups = useMemo(() => (file ? copyGroups(file) : []), [file]);
  const partOwn = useMemo(() => {
    const out: Record<string, PartOwn> = { ...setup.partsOwn };
    for (const [m, f] of Object.entries(added)) if (f.part_settings) out[`+${m}`] = f.part_settings;
    return out;
  }, [setup.partsOwn, added]);
  // (an added model counts from the start: its shape may still be loading)
  const hereIds = file ? [...new Set([...groups.map((g) => g.oid), ...(values.parts ?? []).map((e) => objectOf(e.id)).filter((id) => id.startsWith("+"))])]
    : [...new Set([...Object.keys(partOwn), ...Object.keys(values.partSettings), ...(values.parts ?? []).map((e) => objectOf(e.id))])]
      .filter((id) => !id.startsWith("+") || (values.parts ?? []).some((e) => objectOf(e.id) === id));
  const partEdits = editsFor(values.partSettings, hereIds);
  const lostSettings = groups.flatMap((g) => { const names = added[modelOf(g.oid) ?? ""]?.settings_lost; return names?.length ? [{ name: g.name, names }] : []; });
  const hasPartSettings = hereIds.some((id) => partOwn[id] || partEdits[id]) || lostSettings.length > 0;
  const partChoice = hasPartSettings ? { use_part_settings: values.usePartSettings, ...(Object.keys(partEdits).length ? { part_settings: partEdits } : {}) } : {};
  const ownOf = (oid: string) => {
    const v = partValues(partOwn[oid], partEdits[oid]);
    if (!values.keepMarks) delete v.support_coverage;   // without the paint the slicer ignores "Painted only"
    return v;
  };
  const partLines = groups.map((g) => ({ id: g.oid, name: g.parts.length > 1 ? `${g.name} ×${g.parts.length}` : g.name,
    text: differences(spec, eff, ownOf(g.oid)), areas: areasOf(spec, eff, partOwn[g.oid], partEdits[g.oid]) }))
    .filter((l) => l.text.length || l.areas.length);

  const useOwn = hasPartSettings && values.usePartSettings;
  const printing = groups.filter((g) => g.parts.some((p) => edits[p.id].include));
  const bareSmall = useOwn ? printing.filter((g) => smallIds.has(g.oid) && ownOf(g.oid).brim_type === "no_brim").map((g) => g.name) : [];
  const keeps: Record<string, number> = {};   // by setting: the parts that will not follow the plate's value
  if (useOwn) for (const g of printing) for (const s of differing(spec, eff, ownOf(g.oid))) keeps[s.id] = (keeps[s.id] ?? 0) + 1;
  const mixedLayers = useOwn && usedTrays.length > 1 && new Set(printing.map((g) => Number(ownOf(g.oid).layer_height ?? eff.layer_height))).size > 1;
  const partSheet = { summary: (oid: string) => { const l = values.usePartSettings && partLines.find((x) => x.id === oid); return l ? [...l.text, ...l.areas].join(" · ") : ""; }, onOpen: setSetting };
  const picks = groups.map((g) => ({ id: g.oid, name: g.name || "Part", count: g.parts.length }));

  /** Filament number of an added model (its parts carry it; 1 unless chosen). */
  const colourOf = (oid: string) => (values.parts ?? []).find((e) => `+${modelOf(e.id)}` === oid && e.colour)?.colour ?? 1;
  const withColours = (list: PartEdit[], pick: Record<string, number> = {}): PartEdit[] => list.map((e) => {
    const m = modelOf(e.id);
    if (!m) return { id: e.id, include: e.include, transform: e.transform };
    const c = pick[`+${m}`] ?? colourOf(`+${m}`);
    return { id: e.id, include: e.include, transform: e.transform, ...(c > 1 ? { colour: c } : {}) };
  });
  const listOf = (e: Record<string, PlateEdit>): PartEdit[] => file!.parts.map((p) => ({ id: p.id, include: e[p.id].include, transform: e[p.id].transform }));

  const setEdits = (next: Record<string, PlateEdit>) => {
    if (file) setup.patch({ parts: withColours(listOf(next)) });
  };

  async function arrange() {
    if (!file) return;
    setError(""); setArranging(true);
    try {
      const sent = withColours(listOf(edits));
      const r = await arrangeParts(model.id, plate, sent, partChoice);
      const left = r.unplaced?.length ?? 0;
      setFit(left ? { placed: sent.filter((p) => p.include).length - left, total: sent.filter((p) => p.include).length } : null);
      setup.patch({ parts: withColours(r.parts.map((p): PartEdit => ({ id: p.id, include: p.include, transform: p.transform }))) });
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setArranging(false);
    }
  }

  /** Copy count of one object: the list changes at once (new copies stacked), then Auto-arrange spreads them. */
  function copiesOf(oid: string, n: number) {
    if (!file || !baseFile) return;
    setup.patch({ parts: withColours(setCopyCount(file, baseFile, edits, oid, n)) });
    setFit(null);
    setWantArrange(true);
  }
  function undoCopies() {
    if (!file || !baseFile) return;
    setup.patch({ parts: withColours(resetCopies(file, baseFile, edits)) });
    setFit(null); setWantArrange(false);
  }
  /** Put other library models on this plate in one go; the ones that cannot join are named, the rest still do. */
  async function addModels(ms: { id: string; name: string }[]) {
    if (!file || ms.length === 0) return;
    setAdding((s) => ({ open: s.open, busy: "all" }));
    const flats: Record<string, PartsFile> = {};
    const entries: PartEdit[] = [];
    const refused: string[] = [];
    for (const m of ms) {
      try {
        flats[m.id] = await loadFlat(m.id);
        entries.push(addModelEntry(m.id, flats[m.id]));
      } catch (e) {
        refused.push(ms.length > 1 ? `${m.name}: ${(e as Error).message}` : (e as Error).message);
      }
    }
    if (entries.length) {
      setAdded((a) => ({ ...a, ...flats }));
      setup.patch({ parts: withColours([...listOf(edits), ...entries]) });
      setFit(null); setWantArrange(true);
    }
    setAdding((s) => (refused.length ? { open: s.open, error: refused.join(" · ") } : { open: false }));
    if (refused.length) setError(refused.join(" · "));
  }
  function dropModel(oid: string) {
    if (!file) return;
    setup.patch({ parts: withColours(removeModel(file, edits, oid)) });
    setFit(null); setWantArrange(true);
  }
  function pickColour(oid: string, t: number) {
    if (file) setup.patch({ parts: withColours(listOf(edits), { [oid]: t }) });
  }
  const onPlate = [...new Set((values.parts ?? []).map((e) => modelOf(e.id)).filter(Boolean) as string[])];
  const hasMarks = !!plateInfo.support_marks || onPlate.some((m) => added[m]?.support_marks);
  const showMarks = hasMarks && supportsOn && values.keepMarks;   // drawn while the slicer will use them
  const markUrls = JSON.stringify(showMarks ? [
    ...(plateInfo.support_marks ? [["", marksUrl(model.id, plate)]] : []),
    ...onPlate.filter((m) => added[m]?.support_marks).map((m) => [m, flatMarksUrl(m)])] : []);
  const [markFiles, setMarkFiles] = useState<Record<string, PartsFile>>({});   // by address, so switching them off and on is instant
  useEffect(() => {
    let live = true;
    for (const [, url] of JSON.parse(markUrls) as [string, string][]) {
      if (!markFiles[url]) loadMarks(url).then((f) => live && setMarkFiles((a) => ({ ...a, [url]: f })), (e) => console.error("painted supports failed", e));
    }
    return () => { live = false; };
  }, [markUrls]); // eslint-disable-line react-hooks/exhaustive-deps
  const marks = useMemo(() => {
    const got = (JSON.parse(markUrls) as [string, string][]).filter(([, url]) => markFiles[url]);
    if (!got.length) return null;
    const out: Marks = { added: {} };
    for (const [m, url] of got) { if (m) out.added[m] = markFiles[url]; else out.base = markFiles[url]; }
    return out;
  }, [markUrls, markFiles]);
  const onlyBlocked = useMemo(() => !!marks && !asksForSupport([marks.base, ...Object.values(marks.added)].filter((f): f is PartsFile => !!f?.colours)), [marks]);
  const joined = useRef(false);
  useEffect(() => {
    if (joined.current || !together?.length || !file || !values.process) return;
    joined.current = true;
    onTogether?.();
    void addModels(together.filter((m) => !onPlate.includes(m.id)));
  }); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => {   // a short pause so several taps on + arrange once
    if (!wantArrange || arranging) return;
    const t = setTimeout(() => { setWantArrange(false); void arrange(); }, 450);
    return () => clearTimeout(t);
  }); // eslint-disable-line react-hooks/exhaustive-deps
  const own = useMemo(() => Object.fromEntries(copyGroups(baseFile ?? { origin: [0, 0], parts: [], positions: new Float32Array(0), colours: new Uint8Array(0) }).map((g) => [g.oid, g.parts.length])), [baseFile]);
  const fitNote = fit ? `${fit.placed} of ${fit.total} fit on the plate. The other ${fit.total - fit.placed} are left off; lower the copy count or print them in a second go.` : undefined;

  function sliceBody(): SliceRequest {
    const body: SliceRequest = {
      plate, process: values.process,
      overrides: diffOverrides({ ...(values.useDesigner ? designer : {}), ...values.overrides }, preset),
      slots: plan.slots as Record<string, number>, bed_level: values.bedLevel, plate_type: values.plateType,
      profiles: Object.fromEntries(Object.entries(values.profiles).filter(([t]) => usedTrays.includes(Number(t))).map(([t, n]) => [String(t), n])),
    };
    if (hasMarks) body.keep_support_marks = values.keepMarks;
    Object.assign(body, partChoice);
    if (isStl && values.orient) body.orient = true;   // only sent when on, like the server stores it
    if (edited && file) {
      body.parts = withColours(listOf(edits));
    }
    return body;
  }

  const { here, finished: finishedAway } = useAway();
  /** Every loose piece as its own part of a new model, which opens; this model stays as it is. */
  async function split() {
    setSplitting({ busy: true, error: "" });
    try {
      await setup.flush();   // the server splits with the saved settings of the parts
      const r = await api<{ model: Model }>(`/api/library/models/${model.id}/plates/${plate}/split`, { method: "POST", json: { process: values.process } });
      if (!here.current) { finishedAway(`${r.model.name} is in your library`); return; }
      setSplitting({ busy: false, error: "" });
      setParts(false);
      onOpenModel?.(r.model.id);
    } catch (e) {
      if (!here.current) { finishedAway(`Split failed: ${(e as Error).message}`, "error"); return; }
      setSplitting({ busy: false, error: (e as Error).message });
    }
  }

  async function slice() {
    setError(""); setBusy(true);
    try {
      onSliced(await startSlice(model.id, sliceBody()));
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(false);
    }
  }

  // Optional (Me > Slicing): start slicing quietly once the setup is loaded. The server hands the same slice back when Slice is pressed.
  const autoSliced = useRef("");
  useEffect(() => {
    const key = `${model.id}:${plate}`;
    if (!autoSliceOn() || !setup.ready || !status || !values.process || included === 0 || autoSliced.current === key) return;
    autoSliced.current = key;
    startSlice(model.id, sliceBody()).catch(() => {}); // quiet: pressing Slice shows any real error
  }); // eslint-disable-line react-hooks/exhaustive-deps

  if (setup.error && !setup.ready) return <Banner kind="error" role="alert">{setup.error}</Banner>;
  if (!setup.ready) return <p className="text-sm text-muted">Loading…</p>;

  const processes = values.process && !setup.processes.includes(values.process) ? [values.process, ...setup.processes] : setup.processes;
  const infill = eff.sparse_infill_density;
  const adv = [changesText(n), groupSummary("quality", eff), groupSummary("strength", { wall_loops: eff.wall_loops }), infill != null ? `${infill}%` : ""].filter(Boolean).join(" · ");

  const plateView = file
    ? <PlateView parts={file.parts} meshes={file} filamentColours={filamentColours} edits={edits} marks={marks} />
    : <PlateLoading failed={partsFailed} onRetry={() => setPartsTry((n) => n + 1)} />;
  const controls = (
    <div className="space-y-5" data-testid={desktop ? "controls-column" : undefined}>
      {(setup.error || setup.saveError) && <Banner kind="error" role="alert">{setup.error || setup.saveError}</Banner>}
      {setup.suggestedNewer && (
        <div className="flex items-center gap-3 rounded-[12px] bg-raised px-4 py-2 text-sm">
          <span className="flex-1">Claude suggested new settings</span>
          <Button kind="primary" onClick={() => void setup.useSuggested()}>Use them</Button>
        </div>
      )}
      <SavedHint at={setup.savedAt} />
      {!desktop && plateView}

      {file && (
        <section className={CARD}>
          <SectionHeading>{`Parts · ${included} of ${file.parts.length}`}</SectionHeading>
          <div className="grid grid-cols-3 gap-2 [&>*]:min-w-0 [&>*]:whitespace-nowrap [&>*]:px-2">
            <Button onClick={() => setParts(true)}><ListChecks {...ICON_SM} />Manage</Button>
            <Button onClick={() => setEditing(file.parts[0].id)}><Box {...ICON_SM} />Edit 3D</Button>
            <Button onClick={() => void arrange()} disabled={arranging}><LayoutGrid {...ICON_SM} />{arranging ? "Arranging…" : "Arrange"}</Button>
          </div>
          {included === 0 && <Banner kind="warn">Pick at least one part to print</Banner>}
          {(wantArrange || arranging) && copied && <p role="status" className="text-sm text-muted">Arranging the copies…</p>}
          {fitNote && <Banner kind="warn">{fitNote}</Banner>}
          <div className="-mx-1 flex gap-2 no-scrollbar overflow-x-auto p-1">
            {copied
              ? copyGroups(file).map((g) => {
                const on = g.parts.filter((p) => edits[p.id].include).length;
                return <span key={g.oid} className={`flex min-h-9 shrink-0 items-center rounded-full border border-white/10 bg-raised px-3 text-sm ${on ? "" : "text-muted line-through"}`}>{g.parts.length > 1 ? `${g.name} ×${g.parts.length}` : g.name}</span>;
              })
              : file.parts.map((p) => (
                <span key={p.id} className={`flex min-h-9 shrink-0 items-center rounded-full border border-white/10 bg-raised px-3 text-sm ${edits[p.id].include ? "" : "text-muted line-through"}`}>{p.name}</span>
              ))}
          </div>
        </section>
      )}

      <ColourSlots plan={plan} mode={values.colourMode} onMode={(m) => setup.patch({ colourMode: m })}
        onPick={(t, tray) => setup.patch({ slots: { ...values.slots, [t]: tray } })} onSingle={(tray) => setup.patch({ singleSlot: tray })} />

      <FilamentProfiles trays={usedTrays} status={status} profiles={values.profiles} smooth={values.plateType === "smooth"}
        onPick={(tray, name) => {
          const next = { ...values.profiles };
          if (name) next[tray] = name; else delete next[tray];
          setup.patch({ profiles: next });
        }} />

      <section className={`${CARD} !space-y-4`}>
      <div>
        <p className={`mb-1 ${LABEL}`}>Build plate</p>
        <Segmented label="Build plate" value={values.plateType} onChange={(id) => setup.patch({ plateType: id })} options={[["textured", "Textured"], ["smooth", "Smooth"]]} />
      </div>

      <div>
        <p className={`mb-1 ${LABEL}`}>Process</p>
        <div role="radiogroup" aria-label="Process type" className="grid grid-cols-2 gap-2">
          {processChoices(processes).map((c) => {
            const on = values.process === c.process;
            return (
              <button key={c.id} type="button" role="radio" aria-checked={on} aria-label={`${c.label}: ${c.process}`}
                onClick={() => setup.patch({ process: c.process })}
                className={`flex min-h-16 flex-col justify-start rounded-[16px] px-3 py-2.5 text-left ${on ? "bg-accent/15 ring-2 ring-accent" : "bg-raised"}`}>
                <span className="block text-sm font-semibold">{c.label}</span>
                <span className="block text-xs text-muted">{c.hint}</span>
              </button>
            );
          })}
        </div>
        {layerChanged && (
          <div className="mt-2 flex items-center gap-2 rounded-[12px] bg-warn/10 px-3 py-2 text-xs text-warn">
            <span className="flex-1">Layer height changed from the preset</span>
            <span className="num text-warn/70">{`${Number(presetLayer).toFixed(2)} → ${Number(eff.layer_height).toFixed(2)} mm`}</span>
            <button type="button" aria-label="Undo layer height" onClick={undoLayer} className="min-h-8 rounded-full px-2 font-semibold">Undo</button>
          </div>
        )}
      </div>

      <label className={`block ${LABEL}`}>Other presets
        <select aria-label="Process" value={values.process} onChange={(e) => setup.patch({ process: e.target.value })} className={`${FIELD} mt-1`}>
          {processes.map((p) => <option key={p} value={p}>{p}</option>)}
        </select>
      </label>
      </section>

      <DesignerSettings spec={spec} preset={preset} designer={designer} mine={values.overrides} on={values.useDesigner}
        onToggle={() => setup.patch({ useDesigner: !values.useDesigner })} />
      {hasPartSettings && file && <PartSettingsCard on={values.usePartSettings} lines={partLines} lost={lostSettings}
        supportsOff={!supportsOn && groups.some((g) => hasSupportValues(ownOf(g.oid)))}
        onToggle={() => setup.patch({ usePartSettings: !values.usePartSettings })} />}
      {mixedLayers && <Banner kind="warn">Parts have different layer heights. With several colours that adds many colour changes, and there is no prime tower.</Banner>}
      <Row icon={<Wrench {...ICON} />} title="Supports" sub={groupSummary("support", eff) + (hasMarks && !supportsOn ? " · has painted supports" : "")} onOpen={() => setSheet({ group: "support" })}
        trailing={<Toggle label="Supports" on={supportsOn} onChange={() => setup.setOverride("supports", !supportsOn)} />} />
      {hasMarks && supportsOn && <Row icon={<Paintbrush {...ICON} />} title="Use designer's painted supports" wrap
        sub="This model has hand-painted support areas"
        trailing={<Toggle label="Use designer's painted supports" on={values.keepMarks} onChange={() => setup.patch({ keepMarks: !values.keepMarks })} />} />}
      {smallPlate && brimOn && (
        <div role="status" className="flex items-center gap-3 rounded-[16px] bg-accent/10 px-3 py-2.5 text-sm">
          <span className="min-w-0 flex-1">
            <span className="block font-semibold">{`Brim on: small parts`}</span>
            <span className="block text-xs text-muted">{`Some parts are under ${SMALL_PART_MM} × ${SMALL_PART_MM} mm, so a ${SMALL_BRIM_MM} mm brim helps them stick.`}</span>
            {bareSmall.length > 0 && <span className="block text-xs text-warn [overflow-wrap:anywhere]">{`Still no brim: ${bareSmall.join(", ")}`}</span>}
          </span>
          <button type="button" aria-label="Turn off brim" onClick={() => { const { brim_width: _w, ...rest } = values.overrides; setup.patch({ overrides: { ...rest, brim_type: "no_brim" } }); }}
            className="min-h-9 shrink-0 rounded-full bg-raised px-3 text-xs font-semibold">Turn off</button>
        </div>
      )}
      {isStl && <Row icon={<RotateCw {...ICON} />} title="Auto-orient"
        sub={values.orient ? "On · OrcaSlicer picks the best way up" : "Off · prints the way the file is"}
        trailing={<Toggle label="Auto-orient" on={values.orient} onChange={() => setup.patch({ orient: !values.orient })} />} />}
      <Row icon={<Grid3x3 {...ICON} />} title="Bed levelling"
        sub={values.bedLevel ? "On · levels before printing" : "Off · skips levelling, uses the printer's saved bed mesh"}
        trailing={<Toggle label="Bed levelling" on={values.bedLevel} onChange={() => setup.patch({ bedLevel: !values.bedLevel })} />} />
      <Row icon={<SlidersHorizontal {...ICON} />} title="Advanced settings" sub={adv}
        onOpen={() => setSheet({})} trailing={<ChevronRight {...ICON_SM} className="text-faint" />} />

      {error && <Banner kind="error" role="alert">{error}</Banner>}
      <ActionBar room={false}>
        <Button kind="primary" className={pillPrimary} onClick={() => void slice()} disabled={busy || !values.process || included === 0}>
          <Scissors {...ICON_SM} />{busy ? "Slicing…" : "Slice"}
        </Button>
      </ActionBar>

      {file && (
        <PartsSheet open={parts} file={file} edits={edits} onChange={setEdits} onArrange={() => void arrange()} arranging={arranging || wantArrange}
          copies={{ own, busy: arranging || wantArrange, note: fitNote, onCount: copiesOf, onReset: undoCopies,
            addModel: () => setAdding({ open: true }), removeModel: dropModel, filaments: fileTools(info, plateInfo).map((t) => ({ t: t.t, color: t.color })), colourOf, onColour: pickColour }}
          settings={partSheet}
          split={onOpenModel ? { run: () => void split(), ...splitting } : undefined}
          onEdit={(id) => { setParts(false); setEditing(id); }} onClose={() => setParts(false)} />
      )}
      {setting && (
        <PartSettingsSheet key={setting.join()} parts={picks.filter((p) => setting.includes(p.id))} others={picks.filter((p) => !setting.includes(p.id))}
          spec={spec} plate={eff} own={partOwn} edits={partEdits} on={values.usePartSettings}
          onChange={(next) => setup.patch({ partSettings: next })} onClose={() => setSetting(null)} />
      )}
      <AddModelSheet open={adding.open} busy={!!adding.busy} error={adding.error} current={model} onPlate={onPlate} onAdd={(ms) => void addModels(ms)} onClose={() => setAdding({ open: false })} />
      {file && editing && (
        <Editor file={file} edits={edits} onChange={setEdits} partId={editing} onClose={() => setEditing(null)}
          onArrange={() => void arrange()} arranging={arranging} filamentColours={filamentColours} marks={marks} settings={partSheet} />
      )}
      <AdvancedSheet open={!!sheet} group={sheet?.group} spec={spec} preset={base} process={values.process}
        values={noPaint ? { ...values.overrides, support_coverage: "auto" } : values.overrides}
        hidden={hiddenSettings(eff, usedTrays)} marks={hasMarks && values.keepMarks} onlyBlocked={onlyBlocked} keeps={keeps}
        onChange={setup.setOverride} onReset={setup.reset} onApplyPreset={setup.applyPreset} onClose={() => setSheet(null)} />
    </div>
  );
  if (!desktop) return controls;
  return (
    <div className="grid grid-cols-2 items-start gap-6">
      <div data-testid="plate-column" className="sticky top-4">{plateView}</div>
      {controls}
    </div>
  );
}

/** Stands in for the 3D plate while its parts download: big models take a while, so it counts the seconds. */
function PlateLoading({ failed, onRetry }: { failed: boolean; onRetry: () => void }) {
  const [seconds, setSeconds] = useState(0);
  useEffect(() => {
    if (failed) return;
    setSeconds(0);
    const t = setInterval(() => setSeconds((s) => s + 1), 1000);
    return () => clearInterval(t);
  }, [failed]);
  return (
    <div className="grid aspect-square max-h-[420px] w-full place-items-center rounded-[16px] bg-[#0e0e10] p-6 text-center text-sm text-muted">
      {failed ? (
        <div className="flex flex-col items-center gap-3">
          <p>The 3D view couldn't load.</p>
          <Button onClick={onRetry}><RotateCw {...ICON_SM} />Try again</Button>
        </div>
      ) : (
        <div role="status" aria-label="Loading 3D view" className="flex flex-col items-center gap-2">
          <LoaderCircle {...ICON} className="animate-spin" />
          <p>{`Loading 3D view… ${seconds}s`}</p>
          {seconds >= 5 && <p className="text-xs">Big models take a little while</p>}
        </div>
      )}
    </div>
  );
}
