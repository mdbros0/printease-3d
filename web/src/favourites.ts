import { useCallback, useState } from "react";

const KEY = "printhub.favourites";
const read = (): string[] => { try { return JSON.parse(localStorage.getItem(KEY) ?? "[]"); } catch { return []; } };

/** Models starred on this device (kept in the browser, not on the server). */
export function useFavourites() {
  const [ids, setIds] = useState<string[]>(read);
  const toggle = useCallback((id: string) => {
    setIds((cur) => {
      const next = cur.includes(id) ? cur.filter((x) => x !== id) : [...cur, id];
      localStorage.setItem(KEY, JSON.stringify(next));
      return next;
    });
  }, []);
  const remove = useCallback((gone: string[]) => {
    setIds((cur) => {
      const next = cur.filter((x) => !gone.includes(x));
      localStorage.setItem(KEY, JSON.stringify(next));
      return next;
    });
  }, []);
  return { ids, remove, has: (id: string) => ids.includes(id), toggle };
}
