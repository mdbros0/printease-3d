import { useEffect, useRef } from "react";
import { useToast } from "./toast";

/** For long work the laptop goes on with after the page is left. `here.current`: the page is still on screen (if not, do
 *  not navigate). `finished`: say how it ended wherever the user is now, and refresh the library. */
export function useAway() {
  const toast = useToast();
  const here = useRef(true);
  useEffect(() => { here.current = true; return () => { here.current = false; }; }, []);
  const finished = (message: string, kind: "info" | "error" = "info") => { toast(message, kind); window.dispatchEvent(new Event("printhub:refresh")); };
  return { here, finished };
}
