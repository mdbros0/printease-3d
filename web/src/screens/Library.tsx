import { useCallback, useEffect, useState } from "react";
import { Box, ChevronRight, Combine, Scissors, Upload } from "lucide-react";
import { uploadForm } from "../api";
import { visibleInterval } from "../visibleInterval";
import { ModelCard } from "../components/ModelCard";
import { ConfirmSheet } from "../components/ConfirmSheet";
import { EmptyState, SkeletonList } from "../components/feedback";
import { ActionBar, Banner, Button, ICON, ICON_SM, Tabs } from "../components/ui";
import { useFavourites } from "../favourites";
import { useToast } from "../toast";
import { deleteModels, listModels, uploadModel, type ActiveSlice, type CombineJob, type Model } from "../library";
import { stageText } from "../components/Slicing";
import type { PrinterState } from "../types";
import { useDesktop } from "../useDesktop";
import { Files } from "./Files";
import { History } from "./History";
import { Browse } from "./Browse";
import { BrowseDetail } from "./BrowseDetail";
import { ModelPage } from "./ModelPage";
import { CombineSheet } from "../components/CombineSheet";
import { ProjectList, ProjectPage } from "./Projects";
import { SliceQueue } from "./SliceQueue";
import { useSliceQueue } from "../sliceQueue";

export type Section = "models" | "projects" | "printer" | "history" | "browse" | "queue";
const SUBTITLE: Partial<Record<Section, string>> = {
  projects: "Sets of plates, in print order", printer: "Files stored on the printer", history: "What you have printed", browse: "Find models online",
};
const SECTIONS: [Exclude<Section, "queue">, string][] = [["browse", "Browse"], ["models", "Models"], ["projects", "Projects"], ["printer", "On printer"], ["history", "History"]];

export interface LibraryRoute { section: Section; modelId: string | null; browse: { source: string; id: string } | null; plate?: number; projectId?: number }

/** `#library`, `#library/projects`, `#library/project/<id>`, `#library/printer`, `#library/history`, `#library/queue`,
 * `#library/model/<id>[/<plate>]`, `#library/browse`, `#library/browse/<source>/<id>` */
export function parseLibraryHash(hash = location.hash): LibraryRoute {
  const [, a, b, c] = hash.replace(/^#/, "").split("/");
  if (a === "model" && b) return { section: "models", modelId: decodeURIComponent(b), browse: null, ...(Number(c) > 0 ? { plate: Number(c) } : {}) };
  if (a === "project" && Number(b) > 0) return { section: "projects", modelId: null, browse: null, projectId: Number(b) };
  if (a === "projects") return { section: "projects", modelId: null, browse: null };
  if (a === "browse") return { section: "browse", modelId: null, browse: b && c ? { source: decodeURIComponent(b), id: decodeURIComponent(c) } : null };
  if (a === "printer" || a === "history" || a === "queue") return { section: a, modelId: null, browse: null };
  return { section: "models", modelId: null, browse: null };
}

export function Library({ status }: { status: PrinterState | null }) {
  const [route, setRoute] = useState(() => {
    // A fresh launch of the app opens on Models, even if the address still says #library/browse from last time
    const fresh = !sessionStorage.getItem("library-opened");
    sessionStorage.setItem("library-opened", "1");
    const r = parseLibraryHash();
    if (fresh && !r.modelId && !r.browse && r.section === "browse" && location.hash.split("/").length <= 2) {
      history.replaceState(null, "", "#library");
      return parseLibraryHash("#library");
    }
    return r;
  });
  const [models, setModels] = useState<Model[] | null>(null);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [busy, setBusy] = useState("");
  const [progress, setProgress] = useState<number | null>(null);
  const [reloadKey, setReloadKey] = useState(0);
  const desktop = useDesktop();
  const toast = useToast();
  const fav = useFavourites();
  const [picking, setPicking] = useState(false);
  const [picked, setPicked] = useState<string[]>([]);
  const [query, setQuery] = useState("");
  const [askDelete, setAskDelete] = useState(false);
  const [combining, setCombining] = useState(false);
  const [imported, setImported] = useState<string[]>([]);   // files just added in one go: offered as "Print together"
  const [joining, setJoining] = useState<{ host: string; others: { id: string; name: string }[] } | null>(null);
  const fresh = (models ?? []).filter((m) => imported.includes(m.id));
  const reading = fresh.some((m) => m.status === "reading");
  const printable = fresh.filter((m) => m.status === "ready");
  function printTogether() {
    const [host, ...others] = [...printable].sort((a, b) => imported.indexOf(a.id) - imported.indexOf(b.id));
    setJoining({ host: host.id, others: others.map((m) => ({ id: m.id, name: m.name })) });
    setImported([]);
    navigate(`library/model/${encodeURIComponent(host.id)}`);
  }
  const q = query.trim().toLowerCase();
  const shown = (models ?? []).filter((m) => !q || m.name.toLowerCase().includes(q))
    .sort((a, b) => Number(fav.has(b.id)) - Number(fav.has(a.id)));
  const stopPicking = () => { setPicking(false); setPicked([]); setAskDelete(false); };
  const tick = (id: string) => setPicked((cur) => (cur.includes(id) ? cur.filter((x) => x !== id) : [...cur, id]));

  async function deletePicked() {
    setAskDelete(false); setError(""); setNotice("");
    try {
      const r = await deleteModels(picked);
      const gone = [...r.deleted, ...r.missing];
      fav.remove(gone);
      load();
      if (r.deleted.length) toast(`${r.deleted.length} ${r.deleted.length === 1 ? "model" : "models"} deleted`);
      if (r.skipped.length) {
        const why = [...new Set(r.skipped.map((x) => x.reason))].join("; ");
        setNotice(`${r.skipped.length} ${r.skipped.length === 1 ? "model was" : "models were"} not deleted: ${why}.`);
      }
      stopPicking();
    } catch (e) {
      setError((e as Error).message);
    }
  }

  useEffect(() => {
    const on = () => setRoute(parseLibraryHash());
    window.addEventListener("hashchange", on);
    return () => window.removeEventListener("hashchange", on);
  }, []);
  const navigate = (hash: string) => { location.hash = hash; setRoute(parseLibraryHash(`#${hash}`)); };

  const load = useCallback(() => {
    listModels().then(setModels, (e: Error) => setError(e.message));
  }, []);
  useEffect(load, [load]);
  const queue = useSliceQueue(load);
  useEffect(() => {
    const on = () => { load(); setReloadKey((k) => k + 1); };
    window.addEventListener("printhub:refresh", on);
    return () => window.removeEventListener("printhub:refresh", on);
  }, [load]);
  // files still being read finish on their own; keep the cards fresh until they do
  const anyReading = models?.some((m) => m.status === "reading") ?? false;
  useEffect(() => {
    if (!anyReading) return;
    return visibleInterval(load, 3000);
  }, [anyReading, load]);

  async function upload(f: File) {
    setError(""); setNotice("");
    setBusy(`Uploading ${f.name}…`); setProgress(0);
    const onProgress = (p: number) => setProgress(p);
    try {
      if (/\.gcode$/i.test(f.name)) {
        const form = new FormData();
        form.append("file", f, f.name);
        await uploadForm("/api/files/upload", form, onProgress);
        setReloadKey((k) => k + 1);
        navigate("library/printer");
      } else {
        const { model, duplicate } = await uploadModel(f, onProgress);
        load();
        if (duplicate) { toast("Already in your library"); navigate(`library/model/${encodeURIComponent(model.id)}`); }
        else { toast("Model added"); navigate("library"); }
      }
    } catch (e) {
      setError((e as Error).message);
    } finally {
      setBusy(""); setProgress(null);
    }
  }

  const { section, modelId, browse, plate, projectId } = route;
  useEffect(() => { if (section !== "models" || modelId) stopPicking(); }, [section, modelId]); // eslint-disable-line react-hooks/exhaustive-deps

  if (modelId) {
    return (
      <div className="px-4 pt-4">
        <ModelPage key={`${modelId}/${plate ?? ""}`} modelId={modelId} status={status} initialPlate={plate}
          together={joining?.host === modelId ? joining.others : undefined} onTogether={() => setJoining(null)} onBack={() => navigate("library")}
          onDeleted={() => { fav.remove([modelId]); load(); toast("Model deleted"); navigate("library"); }}
          onOpenModel={(id) => { load(); navigate(`library/model/${encodeURIComponent(id)}`); }} />
      </div>
    );
  }

  if (projectId) {
    return (
      <div className="px-4 pt-4">
        <ProjectPage id={projectId} onBack={() => navigate("library/projects")}
          onOpenModel={(m, p) => navigate(`library/model/${encodeURIComponent(m)}/${p}`)} />
      </div>
    );
  }

  if (section === "queue") {
    return (
      <div className="px-4 pt-4">
        <SliceQueue rows={queue.rows} combining={queue.combining} onChanged={queue.refresh} onBack={() => navigate("library")}
          onOpenModel={(id) => navigate(`library/model/${encodeURIComponent(id)}`)} />
      </div>
    );
  }

  if (browse) {
    return (
      <div className="px-4 pt-4">
        <BrowseDetail source={browse.source} id={browse.id} onBack={() => (history.length > 1 ? history.back() : navigate("library/browse"))}
          onOpenModel={(s, i) => navigate(`library/browse/${encodeURIComponent(s)}/${encodeURIComponent(i)}`)}
          onImported={(id) => { load(); navigate(`library/model/${encodeURIComponent(id)}`); }}
          onImportedMany={(ids) => { setImported(ids ?? []); load(); navigate("library"); }} />
      </div>
    );
  }

  return (
    <div className="px-4 pt-4">
      <header className="mb-4 flex items-center justify-between">
        <div>
          <h1 className="text-2xl font-bold tracking-tight">Library</h1>
          <p className="num mt-0.5 text-xs font-medium text-muted">{SUBTITLE[section] ?? (models ? `${models.length} ${models.length === 1 ? "model" : "models"}` : "Your models")}</p>
        </div>
        {picking ? (
          <div className="flex gap-2">
            <Button onClick={() => setPicked(models?.map((m) => m.id) ?? [])}>Select all</Button>
            <Button onClick={stopPicking}>Cancel</Button>
          </div>
        ) : (
          <div className="flex items-center gap-2">
            {section === "models" && !!models?.length && <Button onClick={() => setPicking(true)}>Select</Button>}
            <label className="flex h-11 cursor-pointer items-center gap-2 rounded-[12px] bg-accent px-4 text-sm font-semibold text-black">
              <Upload {...ICON_SM} />Upload
              <input id="library-upload" type="file" accept=".3mf,.stl,.gcode" aria-label="Upload model or G-code" className="hidden"
              onChange={(e) => { const f = e.target.files?.[0]; e.target.value = ""; if (f) upload(f); }} />
          </label>
          </div>
        )}
      </header>

      {(queue.rows?.length ?? 0) + queue.combining.length > 0 && <SliceQueueBanner rows={queue.rows ?? []} combining={queue.combining} onOpen={() => navigate("library/queue")} />}

      <div className="mb-4">
        <Tabs label="Library sections" value={section} options={SECTIONS} onChange={(id) => navigate(id === "models" ? "library" : `library/${id}`)} />
      </div>

      <div className="space-y-3">
        {busy && (
          <Banner kind="info">
            {busy}{progress !== null && <span className="num ml-1">{Math.round(progress * 100)}%</span>}
            {progress !== null && (
              <div role="progressbar" aria-label="Upload progress" aria-valuemin={0} aria-valuemax={100} aria-valuenow={Math.round(progress * 100)}
                className="mt-2 h-1.5 overflow-hidden rounded-full bg-white/10">
                <div className="h-full rounded-full bg-accent transition-[width]" style={{ width: `${Math.round(progress * 100)}%` }} />
              </div>
            )}
          </Banner>
        )}
        {notice && <Banner kind="info">{notice}</Banner>}
        {fresh.length > 1 && section === "models" && !picking && (
          <div role="region" aria-label="Just added" className="flex items-center gap-2 rounded-[16px] bg-card p-3">
            <span className="min-w-0 flex-1 text-sm font-semibold">{`${fresh.length} files added`}</span>
            <Button kind="primary" disabled={reading || printable.length < 2} onClick={printTogether}>{reading ? "Reading…" : "Print together"}</Button>
            <Button onClick={() => setImported([])}>Dismiss</Button>
          </div>
        )}
        {error && <Banner kind="error" role="alert">{error}</Banner>}
      </div>

      {section === "models" && (
        <div className="mt-3 space-y-3">
          {models === null && !error && <SkeletonList rows={4} tall />}
          {models?.length === 0 && (
            <EmptyState icon={<Box {...ICON} size={32} />} title="No models yet" hint="Upload a 3MF or STL to start."
              action={<label htmlFor="library-upload" className="mt-2 flex h-11 cursor-pointer items-center gap-2 rounded-[12px] bg-accent px-6 text-sm font-semibold text-black"><Upload {...ICON_SM} />Upload a model</label>} />
          )}
          {!!models?.length && (
            <input type="search" aria-label="Search models" placeholder="Search models" value={query} onChange={(e) => setQuery(e.target.value)}
              className="h-11 w-full rounded-[12px] bg-card px-4 text-sm text-fg placeholder:text-muted" />
          )}
          {!!models?.length && shown.length === 0 && <p className="px-1 text-sm text-muted">No models match “{query.trim()}”</p>}
          <ul className={desktop ? "grid grid-cols-[repeat(auto-fill,minmax(280px,1fr))] gap-3" : "space-y-3"}>
            {shown.map((m) => (
              <ModelCard key={m.id} model={m} selected={picking && picked.includes(m.id)} selectMode={picking} favourite={fav.has(m.id)} onFavourite={() => fav.toggle(m.id)}
                onLongPress={() => { setPicking(true); setPicked([m.id]); }}
                onOpen={() => (picking ? tick(m.id) : navigate(`library/model/${encodeURIComponent(m.id)}`))} />
            ))}
          </ul>
          {picking && (
            <ActionBar>
              <span className="num flex-1 px-4 text-sm font-semibold">{picked.length} selected</span>
              <Button disabled={picked.length < 2} onClick={() => setCombining(true)} className="!rounded-full px-4">Combine</Button>
              <Button kind="danger" disabled={!picked.length} onClick={() => setAskDelete(true)} className="!rounded-full px-5">Delete</Button>
            </ActionBar>
          )}
        </div>
      )}
      {combining && (
        <CombineSheet models={(models ?? []).filter((m) => picked.includes(m.id) && m.status === "ready" && m.info)}
          onClose={() => setCombining(false)}
          onDone={(id) => { setCombining(false); stopPicking(); load(); navigate(`library/model/${encodeURIComponent(id)}`); }} />
      )}
      {askDelete && (
        <ConfirmSheet danger title={`Delete ${picked.length} ${picked.length === 1 ? "model" : "models"}?`}
          message="Their slices are deleted with them. This cannot be undone." confirmLabel="Delete"
          onCancel={() => setAskDelete(false)} onConfirm={deletePicked} />
      )}
      {section === "browse" && (
        <div className="mt-3"><Browse onOpen={(s, id) => navigate(`library/browse/${encodeURIComponent(s)}/${encodeURIComponent(id)}`)} /></div>
      )}
      {section === "projects" && <div className="mt-3"><ProjectList onOpen={(id) => navigate(`library/project/${id}`)} /></div>}
      {section === "printer" && <div className="mt-3"><Files status={status} reloadKey={reloadKey} /></div>}
      {section === "history" && <div className="mt-3"><History status={status} /></div>}
    </div>
  );
}

/** Shown only while something is slicing or combining: what runs now, how many wait, and a way into the queue. */
function SliceQueueBanner({ rows, combining, onOpen }: { rows: ActiveSlice[]; combining: CombineJob[]; onOpen: () => void }) {
  const first: ActiveSlice | undefined = rows[0];
  const job = first ? undefined : combining[0];
  // a combine runs next to a slice, so it only counts as waiting when it is
  const waiting = Math.max(0, rows.length - 1) + combining.filter((j) => j !== job && !j.running).length;
  const also = first && combining.some((j) => j.running);
  const now = first ? (first.live.stage === "slicing" ? `${Math.round(first.live.progress * 100)}%` : stageText({ status: first.status, live: first.live } as never))
    : `${job!.plates} plates`;
  return (
    <button type="button" onClick={onOpen} aria-label="Open the slicing queue" className="mb-4 flex w-full items-center gap-3 rounded-[16px] bg-card p-3 text-left">
      <span className="grid h-10 w-10 shrink-0 place-items-center rounded-full bg-accent/15 text-accent">{first ? <Scissors {...ICON_SM} /> : <Combine {...ICON_SM} />}</span>
      <span className="min-w-0 flex-1">
        <span className="block truncate text-sm font-semibold">{first ? `Slicing ${first.model_name}` : `Combining ${job!.name}`}</span>
        <span className="num block text-xs text-muted">{now}{also ? " · also combining" : ""}{waiting > 0 ? ` · ${waiting} waiting` : ""}</span>
      </span>
      <ChevronRight {...ICON_SM} className="shrink-0 text-faint" />
    </button>
  );
}
