import { createContext, useCallback, useContext, useMemo, useRef, useState, type ReactNode } from "react";

type Kind = "info" | "error";
interface Item { id: number; text: string; kind: Kind }
type Show = (text: string, kind?: Kind) => void;

const Ctx = createContext<Show>(() => {});
/** `const toast = useToast(); toast("Setup saved")`. Does nothing outside a ToastProvider (tests). */
export const useToast = () => useContext(Ctx);

export function ToastProvider({ children }: { children: ReactNode }) {
  const [items, setItems] = useState<Item[]>([]);
  const next = useRef(1);
  const show = useCallback<Show>((text, kind = "info") => {
    const id = next.current++;
    setItems((l) => [...l.slice(-2), { id, text, kind }]);
    setTimeout(() => setItems((l) => l.filter((i) => i.id !== id)), kind === "error" ? 5000 : 2600);
  }, []);
  const value = useMemo(() => show, [show]);
  return (
    <Ctx.Provider value={value}>
      {children}
      <div aria-live="polite" className="pointer-events-none fixed inset-x-0 bottom-[calc(100px+env(safe-area-inset-bottom))] z-[60] flex flex-col items-center gap-2 px-4 desk:bottom-6">
        {items.map((i) => (
          <div key={i.id} role="status"
            className={`toast-in pointer-events-auto max-w-sm rounded-full px-5 py-3 text-sm font-semibold shadow-lg shadow-black/40 ${i.kind === "error" ? "bg-red-500 text-white" : "bg-zinc-100 text-zinc-900"}`}>
            {i.text}
          </div>
        ))}
      </div>
    </Ctx.Provider>
  );
}
