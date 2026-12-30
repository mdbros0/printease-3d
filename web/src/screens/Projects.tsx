import { useCallback, useEffect, useState } from "react";
import { ArrowDown, ArrowUp, ChevronRight, FolderKanban, ListPlus, Minus, Plus, Trash2, X } from "lucide-react";
import { queueJob } from "../queue";
import { useToast } from "../toast";
import { BackButton, Banner, Button, ICON, ICON_SM, StatusDot } from "../components/ui";
import { EmptyState, SkeletonList } from "../components/feedback";
import { ConfirmSheet } from "../components/ConfirmSheet";
import { listModels, type Model } from "../library";
import {
  addItem, createProject, deleteItem, deleteProject, getProject, listProjects, statusText, updateItem, updateProject,
  type Project, type ProjectSummary,
} from "../projects";

const field = "mt-1 w-full rounded-[12px] bg-raised px-3 py-2 text-sm text-fg";
const iconBtn = "grid h-10 w-10 shrink-0 place-items-center rounded-full active:bg-raised disabled:opacity-25";
const done = (p: ProjectSummary) => `${p.done} of ${p.total} done`;

/** Library > Projects: every project with how far along it is, and New project. */
export function ProjectList({ onOpen }: { onOpen: (id: number) => void }) {
  const [rows, setRows] = useState<ProjectSummary[] | null>(null);
  const [error, setError] = useState("");
  const [naming, setNaming] = useState(false);
  const [name, setName] = useState("");
  useEffect(() => { listProjects().then((r) => setRows(Array.isArray(r) ? r : []), (e: Error) => setError(e.message)); }, []);

  async function create() {
    setError("");
    try { onOpen((await createProject(name.trim())).id); } catch (e) { setError((e as Error).message); }
  }

  return (
    <div className="space-y-3">
      {error && <Banner kind="error" role="alert">{error}</Banner>}
      {naming ? (
        <div className="space-y-2 rounded-[16px] bg-card p-3">
          <label className="block text-xs font-medium text-muted">Project name
            <input aria-label="Project name" autoFocus maxLength={80} className={field} value={name} onChange={(e) => setName(e.target.value)}
              onKeyDown={(e) => { if (e.key === "Enter" && name.trim()) void create(); }} /></label>
          <div className="grid grid-cols-2 gap-2">
            <Button onClick={() => { setNaming(false); setName(""); }}>Cancel</Button>
            <Button kind="primary" disabled={!name.trim()} onClick={() => void create()}>Create</Button>
          </div>
        </div>
      ) : (
        <div className="flex items-center justify-between gap-3">
          <p className="num text-sm text-muted">{rows ? `${rows.length} ${rows.length === 1 ? "project" : "projects"}` : ""}</p>
          <Button onClick={() => setNaming(true)}><Plus {...ICON_SM} />New project</Button>
        </div>
      )}
      {rows === null && !error && <SkeletonList rows={3} />}
      {rows?.length === 0 && !naming && (
        <EmptyState icon={<FolderKanban {...ICON} size={32} />} title="No projects yet"
          hint="Group the plates of a set (body, eyes, parts…) to see what's printed and what's next." />
      )}
      <ul className="space-y-2">
        {rows?.map((p) => (
          <li key={p.id}>
            <button onClick={() => onOpen(p.id)} className="flex w-full items-center gap-3 rounded-[20px] bg-card p-3 text-left active:bg-raised">
              <span className={`grid h-12 w-12 shrink-0 place-items-center rounded-[16px] ${p.total > 0 && p.done === p.total ? "bg-accent/15 text-accent" : "bg-accent/15 text-accent"}`}>
                <FolderKanban {...ICON} /></span>
              <span className="min-w-0 flex-1">
                <span className="block truncate font-semibold">{p.name}</span>
                <span className="mt-1.5 flex items-center gap-2">
                  <span className="block h-1.5 flex-1 overflow-hidden rounded-full bg-raised">
                    <span className="block h-full rounded-full bg-accent" style={{ width: `${p.total ? (p.done / p.total) * 100 : 0}%` }} />
                  </span>
                  <span className="num shrink-0 text-xs text-muted">{p.total ? `${p.done}/${p.total}` : "empty"}</span>
                </span>
              </span>
              <ChevronRight {...ICON_SM} className="shrink-0 text-muted" />
            </button>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** One project: its plates in order with status from History; reorder, copies, remove, add, rename, delete. */
export function ProjectPage({ id, onBack, onOpenModel }: { id: number; onBack: () => void; onOpenModel: (modelId: string, plate: number) => void }) {
  const [p, setP] = useState<Project | null>(null);
  const [error, setError] = useState("");
  const [adding, setAdding] = useState(false);
  const [renaming, setRenaming] = useState<string | null>(null);
  const [askDelete, setAskDelete] = useState(false);
  const toast = useToast();
  const load = useCallback(() => {
    getProject(id).then((r) => (Array.isArray(r?.items) ? setP(r) : setError("This project could not be loaded")), (e: Error) => setError(e.message));
  }, [id]);
  useEffect(load, [load]);
  const act = async (fn: () => Promise<unknown>) => {
    setError("");
    try { await fn(); load(); } catch (e) { setError((e as Error).message); }
  };

  return (
    <div>
      <BackButton onClick={onBack} className="mb-2" />
      {error && <Banner kind="error" role="alert">{error}</Banner>}
      {!p && !error && <SkeletonList rows={3} />}
      {p && (
        <>
          <header className="mb-4">
            {renaming !== null ? (
              <div className="flex gap-2">
                <input aria-label="Project name" maxLength={80} className={field} value={renaming} onChange={(e) => setRenaming(e.target.value)} />
                <Button kind="primary" disabled={!renaming.trim()} onClick={() => void act(async () => { await updateProject(id, { name: renaming.trim() }); setRenaming(null); })}>Save</Button>
              </div>
            ) : (
              <button onClick={() => setRenaming(p.name)} aria-label="Rename project" className="text-left text-2xl font-bold tracking-tight">{p.name}</button>
            )}
            <p className="num mt-1 text-xs font-medium text-muted">{done(p)}</p>
          </header>
          {p.items.length === 0 && (
            <EmptyState icon={<FolderKanban {...ICON} size={32} />} title="No plates yet" hint="Add the plates of this set in the order you'll print them." />
          )}
          <ul className="space-y-2">
            {p.items.map((i, n) => (
              <li key={i.id} className="rounded-[20px] bg-card p-3">
                <button aria-label={`Open ${i.model_name}`} onClick={() => onOpenModel(i.model_id, i.plate)} className="flex w-full items-center gap-3 text-left">
                  <span className="relative shrink-0">
                    <img src={`/api/library/models/${encodeURIComponent(i.model_id)}/plates/${i.plate}/thumbnail`} alt="" loading="lazy"
                      className="h-14 w-14 rounded-[12px] bg-raised object-cover" />
                    <span className="num absolute -top-1.5 -left-1.5 grid h-6 w-6 place-items-center rounded-full bg-raised text-xs font-semibold ring-2 ring-card">{n + 1}</span>
                  </span>
                  <span className="min-w-0 flex-1">
                    <span className="line-clamp-2 text-sm font-semibold [overflow-wrap:anywhere]">{i.model_name}</span>
                    <span className="num block text-xs text-muted">{`Plate ${i.plate}`}</span>
                  </span>
                  <span className="shrink-0"><StatusDot tone={i.status === "done" ? "good" : i.status === "printing" ? "live" : "muted"}>{statusText(i)}</StatusDot></span>
                </button>
                <div className="mt-2 flex items-center gap-1 border-t border-line pt-2">
                  <div className="flex items-center rounded-full bg-raised shadow-[inset_0_0_0_1px_rgb(255_255_255_/_0.06)]">
                    <button aria-label={`Fewer copies of ${i.model_name}`} disabled={i.copies <= 1} className={iconBtn}
                      onClick={() => void act(() => updateItem(id, i.id, { copies: i.copies - 1 }))}><Minus {...ICON_SM} /></button>
                    <span className="num min-w-12 text-center text-sm font-semibold" aria-label={`${i.copies} copies`}>{`${i.copies} ×`}</span>
                    <button aria-label={`More copies of ${i.model_name}`} disabled={i.copies >= 99} className={iconBtn}
                      onClick={() => void act(() => updateItem(id, i.id, { copies: i.copies + 1 }))}><Plus {...ICON_SM} /></button>
                  </div>
                  <span className="flex-1" />
                  {p.items.length > 1 && (<>
                    <button aria-label={`Move ${i.model_name} up`} disabled={n === 0} className={iconBtn}
                      onClick={() => void act(() => updateItem(id, i.id, { position: n - 1 }))}><ArrowUp {...ICON_SM} /></button>
                    <button aria-label={`Move ${i.model_name} down`} disabled={n === p.items.length - 1} className={iconBtn}
                      onClick={() => void act(() => updateItem(id, i.id, { position: n + 1 }))}><ArrowDown {...ICON_SM} /></button>
                  </>)}
                  {i.latest_slice_id && (
                    <button aria-label={`Queue ${i.model_name}`} title="Add to Up next" className={iconBtn}
                      onClick={() => void queueJob({ slice_id: i.latest_slice_id! }).then(() => toast(`Added ${i.model_name} to Up next`), (e: Error) => toast(e.message))}><ListPlus {...ICON_SM} /></button>
                  )}
                  <button aria-label={`Remove ${i.model_name}`} className={`${iconBtn} text-danger`}
                    onClick={() => void act(() => deleteItem(id, i.id))}><X {...ICON_SM} /></button>
                </div>
              </li>
            ))}
          </ul>
          <div className="mt-3 space-y-2">
            {adding ? <AddPlate onCancel={() => setAdding(false)} onAdd={(m, pl) => act(async () => { await addItem(id, m, pl); setAdding(false); })} />
              : <Button className="w-full" onClick={() => setAdding(true)}><Plus {...ICON_SM} />Add plate</Button>}
            <Button kind="danger" className="w-full" onClick={() => setAskDelete(true)}><Trash2 {...ICON_SM} />Delete project</Button>
          </div>
          {askDelete && (
            <ConfirmSheet danger title={`Delete ${p.name}?`} message="Only the project is deleted; its models stay in your library." confirmLabel="Delete"
              onCancel={() => setAskDelete(false)} onConfirm={() => void deleteProject(id).then(onBack, (e: Error) => { setAskDelete(false); setError(e.message); })} />
          )}
        </>
      )}
    </div>
  );
}

/** On a model's page: put the plate being viewed into an existing or new project. */
export function AddToProject({ modelId, plate, plateName }: { modelId: string; plate: number; plateName: string }) {
  const [open, setOpen] = useState(false);
  const [projects, setProjects] = useState<ProjectSummary[] | null>(null);
  const [pick, setPick] = useState("");
  const [name, setName] = useState("");
  const [msg, setMsg] = useState("");
  useEffect(() => {
    if (open) listProjects().then((r) => { const rows = Array.isArray(r) ? r : []; setProjects(rows); setPick(rows[0] ? String(rows[0].id) : "new"); }, () => { setProjects([]); setPick("new"); });
  }, [open]);
  async function add() {
    setMsg("");
    try {
      const target = pick === "new" ? (await createProject(name.trim())) : projects!.find((p) => String(p.id) === pick)!;
      await addItem(target.id, modelId, plate);
      setMsg(`Added ${plateName} to ${target.name}`);
      setOpen(false); setName("");
    } catch (e) { setMsg((e as Error).message); }
  }
  if (!open) {
    return (
      <div>
        <Button className="w-full" onClick={() => { setOpen(true); setMsg(""); }}><FolderKanban {...ICON_SM} />Add to project</Button>
        {msg && <p role="status" className="mt-1 text-xs text-muted">{msg}</p>}
      </div>
    );
  }
  return (
    <div className="space-y-2 rounded-[16px] bg-raised/40 p-3">
      <p className="text-sm font-semibold">Add to project</p>
      <p className="-mt-1 truncate text-xs text-muted">{plateName}</p>
      <label className="block text-xs font-medium text-muted">Project
        <select aria-label="Project" className={field} value={pick} onChange={(e) => setPick(e.target.value)}>
          {projects?.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
          <option value="new">New project…</option>
        </select></label>
      {pick === "new" && (
        <label className="block text-xs font-medium text-muted">Project name
          <input aria-label="Project name" maxLength={80} className={field} value={name} onChange={(e) => setName(e.target.value)} /></label>
      )}
      {msg && <p role="alert" className="text-xs text-danger">{msg}</p>}
      <div className="grid grid-cols-2 gap-2">
        <Button onClick={() => setOpen(false)}>Cancel</Button>
        <Button kind="primary" disabled={!projects || (pick === "new" && !name.trim())} onClick={() => void add()}>Add</Button>
      </div>
    </div>
  );
}

function AddPlate({ onAdd, onCancel }: { onAdd: (model: string, plate: number) => Promise<void>; onCancel: () => void }) {
  const [models, setModels] = useState<Model[] | null>(null);
  const [model, setModel] = useState("");
  const [plate, setPlate] = useState(1);
  useEffect(() => { listModels().then((m) => setModels((Array.isArray(m) ? m : []).filter((x) => x.status === "ready")), () => setModels([])); }, []);
  const plates = models?.find((m) => m.id === model)?.info?.plates ?? [];
  return (
    <div className="space-y-2 rounded-[16px] bg-card p-3">
      <label className="block text-xs font-medium text-muted">Model
        <select aria-label="Model" className={field} value={model} onChange={(e) => { setModel(e.target.value); setPlate(1); }}>
          <option value="">Choose a model…</option>
          {models?.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}
        </select></label>
      {plates.length > 0 && (
        <label className="block text-xs font-medium text-muted">Plate
          <select aria-label="Plate" className={field} value={plate} onChange={(e) => setPlate(Number(e.target.value))}>
            {plates.map((pl) => <option key={pl.index} value={pl.index}>{pl.name || `Plate ${pl.index}`}</option>)}
          </select></label>
      )}
      <div className="grid grid-cols-2 gap-2">
        <Button onClick={onCancel}>Cancel</Button>
        <Button kind="primary" disabled={!model} onClick={() => void onAdd(model, plate)}>Add</Button>
      </div>
    </div>
  );
}
