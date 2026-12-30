import { useCallback, useEffect, useState } from "react";
import type { BrowseItem } from "./browse";

const KEY = "printhub.browse.saved";
const EVENT = "printhub:browse-saved";
const read = (): BrowseItem[] => { try { const v = JSON.parse(localStorage.getItem(KEY) ?? "[]"); return Array.isArray(v) ? v : []; } catch { return []; } };

/** Models saved from Browse on this device (kept in the browser). Everything needed to draw the card is stored, so the list works offline. */
export function useSavedBrowse() {
  const [items, setItems] = useState<BrowseItem[]>(read);
  useEffect(() => {
    const on = () => setItems(read());
    window.addEventListener(EVENT, on);
    return () => window.removeEventListener(EVENT, on);
  }, []);
  const has = useCallback((source: string, id: string) => items.some((m) => m.source === source && m.id === id), [items]);
  const toggle = useCallback((m: BrowseItem) => {
    const cur = read();
    const next = cur.some((x) => x.source === m.source && x.id === m.id)
      ? cur.filter((x) => !(x.source === m.source && x.id === m.id))
      : [{ source: m.source, id: m.id, name: m.name, author: m.author, thumbnail: m.thumbnail, downloads: m.downloads, likes: m.likes ?? null, rating: m.rating ?? null }, ...cur].slice(0, 300);
    localStorage.setItem(KEY, JSON.stringify(next));
    window.dispatchEvent(new Event(EVENT));
  }, []);
  return { items, has, toggle };
}
