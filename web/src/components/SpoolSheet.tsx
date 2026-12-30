import { useState } from "react";
import { api } from "../api";
import { Banner, Button, Sheet } from "./ui";
import type { Spool } from "../spools";

const field = "mt-1 h-11 w-full rounded-[12px] bg-raised px-3 text-sm";

function SpoolForm({ spool, slot, onSaved, onCancel }: {
  spool?: Spool; slot?: { tray_id: number; material: string; colour: string }; onSaved: () => void; onCancel: () => void;
}) {
  const [name, setName] = useState(spool?.name ?? "");
  const [material, setMaterial] = useState(spool?.material ?? slot?.material ?? "PLA");
  const [colour, setColour] = useState((spool?.colour ?? slot?.colour ?? "#888888").slice(0, 7));
  const [start, setStart] = useState(String(spool?.start_g ?? 1000));
  const [remaining, setRemaining] = useState(String(spool?.remaining_g ?? 1000));
  const [price, setPrice] = useState(spool?.price == null ? "" : String(spool.price));
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);

  async function save() {
    setBusy(true); setError("");
    try {
      const start_g = Number(start);
      const paid = price.trim() === "" ? null : Number(price);
      if (spool) {
        await api(`/api/spools/${spool.id}`, { method: "PATCH", json: { name, material, colour, start_g, remaining_g: Number(remaining), price: paid } });
      } else {
        const made = await api<Spool>("/api/spools", { method: "POST", json: { name, material, colour, start_g, remaining_g: start_g } });
        if (paid !== null) await api(`/api/spools/${made.id}`, { method: "PATCH", json: { price: paid } });
        if (slot) await api(`/api/spools/${made.id}/assign`, { method: "POST", json: { tray_id: slot.tray_id } });
      }
      onSaved();
    } catch (e) {
      setError((e as Error).message);
      setBusy(false);
    }
  }

  return (
    <>
      <div className="space-y-3">
        {error && <Banner kind="error" role="alert">{error}</Banner>}
        <label className="block text-xs font-medium text-muted">Name
          <input className={field} value={name} onChange={(e) => setName(e.target.value)} /></label>
        <label className="block text-xs font-medium text-muted">Material
          <input className={field} value={material} onChange={(e) => setMaterial(e.target.value)} /></label>
        <label className="block text-xs font-medium text-muted">Colour
          <input type="color" className={`${field} p-1`} value={colour} onChange={(e) => setColour(e.target.value)} /></label>
        <label className="block text-xs font-medium text-muted">Start grams
          <input type="number" inputMode="decimal" className={field} value={start} onChange={(e) => setStart(e.target.value)} /></label>
        <label className="block text-xs font-medium text-muted">Price paid (whole spool, optional)
          <input type="number" inputMode="decimal" min={0} className={field} value={price} onChange={(e) => setPrice(e.target.value)} /></label>
        {spool && (
          <label className="block text-xs font-medium text-muted">Remaining grams
            <input type="number" inputMode="decimal" className={field} value={remaining} onChange={(e) => setRemaining(e.target.value)} /></label>
        )}
      </div>
      <div className="mt-6 grid grid-cols-2 gap-3">
        <Button onClick={onCancel}>Cancel</Button>
        <Button kind="primary" onClick={() => void save()} disabled={busy || !name.trim()}>Save</Button>
      </div>
    </>
  );
}

/**
 * Two jobs: with a `slot`, "Which spool is in slot N?" (matching material first, then New spool…);
 * with a `spool` (or neither), the add/edit form.
 */
export function SpoolSheet({ slot, spool, spools = [], onNoSpool, onClose }: {
  slot?: { tray_id: number; material: string; colour: string };
  spool?: Spool; spools?: Spool[]; onNoSpool?: () => void; onClose: (changed: boolean) => void;
}) {
  const [creating, setCreating] = useState(!slot);
  const [error, setError] = useState("");
  const n = slot ? slot.tray_id + 1 : 0;
  const same = (s: Spool) => s.material.trim().toLowerCase() === (slot?.material ?? "").trim().toLowerCase();
  const sorted = [...spools.filter((s) => !s.archived)].sort((a, b) => Number(same(b)) - Number(same(a)));
  const current = spools.find((s) => s.tray_id === slot?.tray_id && !s.archived);

  async function assign(id: number, tray_id: number | null) {
    setError("");
    try {
      await api(`/api/spools/${id}/assign`, { method: "POST", json: { tray_id } });
      if (tray_id === null) onNoSpool?.();
      onClose(true);
    }
    catch (e) { setError((e as Error).message); }
  }

  const title = slot && !creating ? `Which spool is in slot ${n}?` : spool ? "Edit spool" : "New spool";
  return (
    <Sheet label={title} title={title} onClose={() => onClose(false)}>
        {slot && !creating ? (
          <>
            {error && <div className="mb-3"><Banner kind="error" role="alert">{error}</Banner></div>}
            <ul className="space-y-2">
              {sorted.map((s) => (
                <li key={s.id}>
                  <button aria-label={`Use ${s.name}`} onClick={() => assign(s.id, slot.tray_id)}
                    className="flex min-h-12 w-full items-center gap-3 rounded-[12px] bg-raised px-3 text-left text-sm">
                    <span className="h-6 w-6 shrink-0 rounded-full ring-1 ring-white/10" style={{ background: s.colour }} />
                    <span className="min-w-0 flex-1 truncate font-semibold">{s.name}</span>
                    <span className="num text-xs text-muted">{s.material} · {Math.round(s.remaining_g)} g</span>
                  </button>
                </li>
              ))}
            </ul>
            <div className="mt-3 grid gap-2">
              <Button kind="primary" onClick={() => setCreating(true)}>New spool…</Button>
              {current && <Button onClick={() => void assign(current.id, null)}>No spool tracked</Button>}
            </div>
          </>
        ) : (
          <SpoolForm spool={spool} slot={slot} onSaved={() => onClose(true)} onCancel={() => (slot ? setCreating(false) : onClose(false))} />
        )}
    </Sheet>
  );
}
