import { useCallback, useEffect, useState } from "react";
import { Check, Pencil, Plus, Trash2, Wrench } from "lucide-react";
import { Banner, Button, CARD, ICON_SM } from "./ui";
import { SkeletonList } from "./feedback";
import { addTask, deleteTask, editTask, getMaintenance, markDone, type MaintenanceData, type Task } from "../maintenance";

/** Me > Maintenance: routine jobs counted in printer hours, with Done, edit, and own tasks. */
export function Maintenance() {
  const [data, setData] = useState<MaintenanceData | null>(null);
  const [error, setError] = useState("");
  const [editing, setEditing] = useState<Task | "new" | null>(null);
  const load = useCallback(() => { getMaintenance().then((d) => (Array.isArray(d?.tasks) ? setData(d) : setError("Maintenance is not available")), (e: Error) => setError(e.message)); }, []);
  useEffect(load, [load]);
  useEffect(() => {
    if (data && location.hash === "#maintenance") document.getElementById("maintenance")?.scrollIntoView({ block: "start" });
  }, [data]);

  const act = async (fn: () => Promise<unknown>) => {
    setError("");
    try { await fn(); load(); } catch (e) { setError((e as Error).message); }
  };

  return (
    <div className={CARD}>
      {error && <Banner kind="error" role="alert">{error}</Banner>}
      {!data && !error && <SkeletonList rows={3} />}
      {data && (
        <>
          <p className="text-xs text-muted">Printer hours so far: <span className="num">{Math.round(data.hours)}</span></p>
          <ul className="divide-y divide-line">
            {data.tasks.map((t) => {
              const pct = Math.min(100, Math.round((t.since_h / t.interval_h) * 100));
              return (
                <li key={t.id} className="py-3">
                  <div className="flex items-center gap-2">
                    <span className="flex-1 text-sm font-medium">{t.name}</span>
                    {t.due && <span className="rounded-full bg-warn/20 px-2 py-0.5 text-[11px] font-semibold text-warn">Due</span>}
                    <button type="button" aria-label={`Edit ${t.name}`} onClick={() => setEditing(t)}
                      className="grid h-9 w-9 place-items-center rounded-full bg-raised"><Pencil {...ICON_SM} /></button>
                    {!t.builtin && (
                      <button type="button" aria-label={`Delete ${t.name}`} onClick={() => void act(() => deleteTask(t.id))}
                        className="grid h-9 w-9 place-items-center rounded-full bg-raised"><Trash2 {...ICON_SM} /></button>
                    )}
                    <button type="button" aria-label={`Done: ${t.name}`} onClick={() => void act(() => markDone(t.id))}
                      className="flex h-9 items-center gap-1 rounded-full bg-raised px-3 text-xs font-semibold"><Check {...ICON_SM} />Done</button>
                  </div>
                  <div className="mt-2 flex items-center gap-2">
                    <div className="h-1.5 flex-1 overflow-hidden rounded-full bg-raised">
                      <div className={`h-full ${t.due ? "bg-warn" : "bg-accent"}`} style={{ width: `${pct}%` }} />
                    </div>
                    <span className="num text-[11px] text-muted">{Math.round(t.since_h)} / {Math.round(t.interval_h)} h</span>
                  </div>
                  {t.done_on && <p className="mt-1 text-[11px] text-muted">Last done {t.done_on}</p>}
                </li>
              );
            })}
          </ul>
          {editing ? (
            <TaskForm task={editing === "new" ? null : editing} onCancel={() => setEditing(null)}
              onSave={(name, h) => act(async () => {
                if (editing === "new") await addTask(name, h); else await editTask(editing.id, name, h);
                setEditing(null);
              })} />
          ) : (
            <Button kind="secondary" className="w-full" onClick={() => setEditing("new")}><Plus {...ICON_SM} />Add task</Button>
          )}
        </>
      )}
    </div>
  );
}

function TaskForm({ task, onSave, onCancel }: { task: Task | null; onSave: (name: string, h: number) => Promise<void>; onCancel: () => void }) {
  const [name, setName] = useState(task?.name ?? "");
  const [hours, setHours] = useState(task ? String(task.interval_h) : "");
  const field = "mt-1 w-full rounded-[12px] bg-raised px-3 py-2 text-sm text-fg";
  const h = Number(hours);
  const ok = name.trim().length > 0 && name.trim().length <= 60 && hours.trim() !== "" && h >= 1 && h <= 10000;
  return (
    <div className="space-y-3 rounded-[16px] bg-raised/40 p-3">
      <label className="block text-xs font-medium text-muted">Task
        <input aria-label="Task" maxLength={60} className={field} value={name} disabled={!!task?.builtin}
          onChange={(e) => setName(e.target.value)} /></label>
      <label className="block text-xs font-medium text-muted">Every (hours)
        <input aria-label="Every (hours)" type="number" inputMode="decimal" min={1} max={10000} className={field} value={hours}
          onChange={(e) => setHours(e.target.value)} /></label>
      <div className="grid grid-cols-2 gap-2">
        <Button kind="secondary" onClick={onCancel}>Cancel</Button>
        <Button kind="primary" disabled={!ok} onClick={() => void onSave(name.trim(), h)}>Save</Button>
      </div>
    </div>
  );
}

/** A quiet line on the Printer tab while idle, naming maintenance that is due. */
export function MaintenanceBanner({ idle }: { idle: boolean }) {
  const [due, setDue] = useState<string[]>([]);
  useEffect(() => {
    if (!idle) return;
    let live = true;
    getMaintenance().then((d) => live && setDue((d.tasks ?? []).filter((t) => t.due).map((t) => t.name)), () => {});
    return () => { live = false; };
  }, [idle]);
  if (!idle || due.length === 0) return null;
  return (
    <a href="#maintenance" className="flex items-center gap-2 rounded-[16px] bg-warn/10 px-4 py-3 text-sm text-warn">
      <Wrench {...ICON_SM} /><span className="flex-1">Maintenance due: {due.join(", ")}</span>
    </a>
  );
}
